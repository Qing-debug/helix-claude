# DES-B1b: windows over the game (overlay finder, known windows, masks, title bar, rune panel; M2, M3; keep rule for recordings)

Status: 2026-12-22, for agents to build from. Corrected the same day after the reviews DES-B1R, DES-B5R (R5) and DES-B1R2 after the ruling on DES-B1R2-D1 (`notes/ADJ273.md`, item 1), and after DES-B1R3 with the ruling on DES-B1R3-D1 (`notes/DES-B1-F4.md`). Design = `2026-12-22-full-bot-system-design.md` (p2-design, 3c6aa6b). First piece = `2026-12-22-full-bot-b1a-screen.md` ("B1a"); its 2.6 is the seam, its 2.8 the picture format.
Marks: **[M]** measured here on saved pictures (`scripts/full-bot/des-b1b/`, gitignored), **[R]** measured by the review DES-B1R (`scripts/full-bot/des-b1r/`, gitignored), **[M, name]** measured by the unit named: DES-B1R2 (`scripts/full-bot/des-b1r2/`), ADJ273 (`scripts/full-bot/adj273/`), DES-B1-F3 (`scripts/full-bot/des-b1-f3/`), DES-B1R3 (`scripts/full-bot/des-b1r3/`), DES-B1-F4 (`scripts/full-bot/des-b1-f4/`), all gitignored, **[B1a]**, **[D]** the design, **[C]** the code, **[F]** first value, nobody measured it, **[I]** inferred.

## Part 1. Scope, inputs, gives and takes

**In scope:** the real `WindowFinder` behind B1a's seam (`look`, `expect`), the lifecycle and ages of an `Overlay`, windows that fade in, masks, the known-windows file, the death window's place in it, the Lie Detector's title, matching the rune panel, `title_active`, the picture parts of M2 and M3, the keep rule for recordings, the finder's test on play at the real pace with M13 (U5).
**Not here:** everything of B1a; the budget command (B6a, unit 5a) and the covered-window test with its paste helper (B6a, unit 5b); what a reader does with an overlay (`unsure`, `WatchRules`, `may_press`: B6a); the focus pass and the test with a test window (B6b).

**Pictures used [M]**, all from before the game patch of 2026-12-22:

| Set | Pace | What it can show | What it cannot |
|---|---|---|---|
| `data/recordings/ff2_2026-10-21`, 307 pictures | 0.29 s | she hangs on a rope, monsters move, camera still; HUD small changes; title bar active and inactive | a scrolling world |
| `data/runes/capture/wild_boar_land_2026-12-14`, 1200 pictures | **1 s** | real play with a scrolling world, attacks, damage numbers, moving fog, the notice of the rune curse, menus, a level-up; title bar active and inactive | the finder at its real pace: at 1 s the camera jumps by up to a whole screen between two pictures |
| `data/runes/spin_videos/Untitled*.mp4`, 60 pictures per second, 3 to 6 s each, other players' streams | sampled at 0.2 s | the current rune panel, other classes' effects, short scrolls | exact pixels (video compression); one of the four is a zoomed cut and useless here |
| `data/runes/frames/*.jpg` with `panels.csv` | single | the panel model's boxes on older panels | time |
| `data/web_minimaps/2026-10-26/gh-easymaple-lie_detector_*.png` | single | third-party pictures of the two Lie Detector windows (O18) at their real size (1:1 of a 1024x768 game; the game does not scale its windows): warning 448x395, test 767x597, with a frame, a title and a foot line that stand still and a field whose shape may move | the look on Hong's client, how they open, whether the field moves |

**There is no recording at 5 per second of a moving, fighting character.** Every number about false alarms while the world scrolls therefore waits for a new recording: unit U5 of part 4 makes it.

**Gives** (names as in design §4.11 and B1a 2.6)

| Name | Module | Thread, clock, units | Error value |
|---|---|---|---|
| `OverlayFinder`, a `WindowFinder`: `look(cut, anchored=...) -> WindowLook`, `expect(kind, box, until_ns)` | `src/screen/windows.py` | `look` on hud-watch, in order of `t_ns`; `expect` any thread. Clock = the pictures' `t_ns` (`perf_counter_ns`). In and out: `Overlay.box` in screen px; inside: game px | `cut=None`: no overlays, `title_active=None`, `death_window=False` |
| `[own]` `OverlayFinder.undecided(box: Box) -> bool` | the same | after a `look`, same thread; for tests, U5 and the covered-window test only, on a second finder without the window (2.5, the three bars); `box` in screen px | - |
| `read_title(rows, layout) -> bool \| None` | `src/screen/title.py` | pure | `None` = unreadable |
| `KnownWindows`, `load_windows(path) -> Result[KnownWindows, str]`, `DEFAULT_WINDOWS` | `src/screen/known_windows.py`, data in `assets/hud/windows.json` with PNG files beside it | any | `Failure` with file and entry |
| `python -m src.screen.windows learn <recording> --at <s> --box x1 y1 x2 y2 --name <name>` | `src/screen/windows.py` | main | exit 2 with the reason |
| `python -m src.screen.windows play <recording>` | the same | main | lists every overlay with its life; exit 0 |
| `python -m src.screen.record keep <folder> --windows <file>` | `src/screen/record.py` | main | 2.10 |

**Takes:** `GameCut`, `WindowLook`, `Overlay`, `HudLayout`, `load_pictures`, `load_expects` (B1a). Nothing outside `src/screen` (leaf, contract j).

## Part 2. The design

### 2.1 The idea, and what the measurements say

A window is found by three facts about a place in the game picture: something **else** was calmly visible there before, what is there now came without the world bringing it by scrolling, and it **stands still**. How old it is, is found afterwards by going back through the last pictures. Nothing about its look is needed.
One window is looked for by its look as well: the Lie Detector, by its title, in every picture (2.7, last part), because the three facts above miss it (below).

A prototype (`finder.py`, `r1.py`, `r2.py`, `s1.py` in the scratch folder) ran over the recordings, with windows pasted in as in B6a 2.10 (light, dark, copy of the same picture; 200x150 and 400x300; at once, 0.5 s and 1.0 s fade) [M]:

| Question | Answer |
|---|---|
| False windows of 1.0 s or older, camera still | 0 in ff2 (307 pictures, 90 s) |
| the same, real play at 1 picture per second | **8 in 480 pictures (8 minutes), all wrong.** All 8 are dated 1 to 3 pictures after a jump or a badly explained scroll; see "What did not work". With the three changes named there: **0 in 1,138 pictures** [R]; one, 00409, in the prototype DES-B1R2 wrote anew from this text, with and without rule 2 of 2.4 [M, DES-B1R2]; gone when rule 3 of 2.4 is carried out as written there [M, DES-B1R3] |
| the same, streams at 0.2 s | 1 in 64 pictures of the three usable ones. It dates from a scroll in which about 1,000 to 1,600 blocks stayed unexplained. With changes (1) and (2) below 5, all after a scroll; with (3) too: 0 [R] |
| Windows of 400x300 found | 151 of 162; 10 of the 11 misses in the most compressed stream |
| Windows of 200x150 found | 84 of 162. The finder sees them, but its old region rule lost them beside a cloud or a monster [R]. **With the region rule of 2.5: every one of the 144 windows (both sizes) pasted into ff2 is found, none later than 1.5 s;** 91 of 96 and 40 of 48 in two compressed streams [R]. Measured with changes (1) and (2) below; (3) was not run with pasted windows there |
| Windows pasted into real play at 1 picture per second, while she moves | 10 to 14 of 25 found, whatever the rule [R]: the jumps of this pace empty the memory. Rule 2 of 2.4 adds a little: of 100 random windows per size, looked for over 8 pictures, 66 instead of 58 of 200x150 and 57 instead of 55 of 400x300 were found, 13 and 9 of them by rule 2; it added no false window in the whole recording [M, DES-B1R2] |
| Windows that open while she moves, made play at 5 pictures per second (a two-layer world from real pictures and real camera paths), with rule 2: a cause within 1.5 s | 200x150: 9 of 26 on Hong's farming path, 14 of 34 on plain walks; 400x300: 8 of 26 and 9 of 34 [M, DES-B1R2] |
| What decides it: 140 light and dark windows of both sizes opened at any moment of the made play | opened in a clear pair with a valid memory under at least 80 % of it: **48 of 48 within 1.5 s**, all on the farming path, where she often stands; the others while she walks: 9 of 66 within 1.5 s, 60 of 66 within 10 s; the others while she stands and attacks: 0 of 26 within 1.5 s, 6 of 26 within 10 s [M, ADJ273] |
| The Lie Detector's two windows | 2.7, last part |
| Pasted at once: cause (1.0 s old) reached after | at most 1.0 s in the clearer stream and 1.6 s in the other (0.2 s), 1.21 s in ff2 (0.29 s) |
| Fade of 0.5 s and 1.0 s: the same | at most 1.2 s at a pace of 0.2 s in the clearer stream, 1.6 s in the other, up to 2.36 s at 0.29 s. Rule 5 of 2.4 (fading) was added after this and is not measured |
| Time per picture | 12 ms standing, 50 to 63 ms while scrolling (first run); up to 270 ms while other agents used all cores |

**How far to trust this table.** The prototype was changed once after its first run over these same pictures: the jump rule (2.3) and the stricter dating (2.5, rule 3) were added because the first version gave 82 false windows in 1,178 pictures of real play. The figures are from the second version on part of the same pictures, so they flatter it. The review looked at 0.7, 0.8 and 0.9 for the dense core on these pictures too, so 0.8 is not proven on unseen ones. In no prototype, so unmeasured: rule 5 of 2.4 (only tried in its simplest form, DES-B1-F4: U2a-2, Done (5)), the frame rule, the weak masks, known windows, the panel area. Rules 2 and 4 of 2.4, and rule 3 through step 5 of 2.3, ran only in DES-B1R2's prototype (`des-b1r2/f4.py`); rule 3 as it is written now only in `des-b1r3/var2.py`.

**What did not work, and the changes (the main risk of this unit).**
- *Scenery that comes back into view looks like a new window.* When the memory took its look while a notice, an effect or fog lay there, the free scenery afterwards differs from it, is new and stands still. Traced by DES-B1R: all 8 are dated 1 to 3 pictures after a jump or a badly explained scroll, and the memory came from that pair, with a drifting cloud or the curse notice in it. In U2a-2, in this order:
  (1) the jump rule as written in 2.3 (the prototype did the opposite and remembered the jump picture);
  (2) the dense core of 2.5;
  (3) after a jump, or in a scroll with more than 20 % of the unmasked blocks unexplained outside the boxes of rule 4 (2.3), the unexplained blocks lose their memory and get a new one only after 1.0 s and two calm pictures (2.3, step 5). With all three: 0 false windows of 1.0 s or older in 1,138 pictures of `wild_boar_land` and in the three usable streams [R].
  But (3) has a price: a window that opens within about 1 s after a scroll has no memory to differ from and was missed (the rune panel in two streams, which (1) and (2) alone did list). Only rule 2 of 2.4 can find it, so **(3) is not finished without rule 2**. (3) must never act while the camera stands still: a big window alone leaves over 20 % unexplained, and the finder would forget what it covers.
  (4) Only if false windows are left: the last 4 calm looks per block, and none is taken as new that fits any of them.
  Straight edges are not used: real windows and false ones have the same number of them [R].
- *A still window of the Lie Detector's size was taken for a camera jump and never listed:* 0 of 12 under a still camera [M, ADJ273], because it fills the two shares of the jump rule by itself. With the exception in 2.3, rule 4, it is found when its inside stands still and it opens in a clear pair: 12 of 12, and 34 of 34 in made play. Opened in an undecided pair it is mostly missed: within 10 s 13 of 48 on walks, 0 of 18 while she stands and attacks [M, DES-B1-F3]. With a moving inside 0 of 52 [M, ADJ273]. So the real one needs its title (2.7).
- *0 false windows in 2.5 hours (§7) is not shown.* These are 20 minutes at 1 picture per second and a few seconds at 0.2 s. U5 is the test.
- *See-through windows are missed in the compressed streams.* On Hong's own client the prototype listed the rune panel and the see-through inventory (`wild_boar_land` 00265 to 00289, 00345) [R]. The covered-window test pastes solid windows, and one see-through look that does not decide (W5).

### 2.2 Blocks and "the same"

`g` = the game part of the cut (`cut.bgr[game_y:]`, columns 0 to 1359), grey, half size (680 x 384, `INTER_AREA`). A *block* is 8 x 8 of these = 16 x 16 game px; the grid is 85 x 48. Two pictures are *the same* in a block when at most 15 % of its pixels differ by more than 10 grey levels [M: holds on PNG and on compressed streams; must hold on JPEG 70, U2].
Everything below is a small array per block; pixels are kept only for: the last picture `G`, the memory `C` (2.4), the anchor look `L`, and a ring of the last 13 half-size pictures with their `t_ns` (2.6 s at the normal pace; 3.4 MB).

### 2.3 Did the world scroll? (per picture, against the picture before)

1. When at least 75 % of the unmasked blocks are the same as before, the shift is (0, 0).
2. Else candidates: the shifts of the pair before first, then the 4 highest peaks of a phase correlation on a quarter-size picture (high-passed, Hann window; the peak at (0, 0) and its neighbours left out), each refined by 1 px in both directions. A shift counts when at least 60 blocks that are not the same become the same under it. The shift with the most blocks, at least 12 % of the unmasked ones, is `d`, the others are layers of the background that move at another speed (parallax). Stop looking as soon as 80 % of the blocks are explained; this is what keeps the time under 60 ms.
3. Each block gets one class: `still` (the same at its place), `moved` (the same under one of the shifts), `out` (under the largest shift it came from outside the picture), else `new`.
4. *Jump:* more than 45 % of the unmasked blocks are `new` **and** more than 25 % in every one of the six parts of the picture (2 rows, 3 columns): the camera moved too far, a portal, or a long hole. All not `still` blocks lose their memory (`C` invalid), and nothing of this picture enters it, also not as `moved` or `out`; step 5 says when they get a new one. **One big window can look like this** [M, DES-B1R2, ADJ273]. So before a pair is called a jump, take the boxes around the dense cores (2.5, rule 1) of the `new` blocks. When every box is at least 70 % full of them, at least 15 % of the unmasked blocks lie outside the boxes, and at most 20 % of those outside are `new` (a ring of one block around each box is left out of both counts, as in `window_pair` of `des-b1r2/f4.py`), the pair is a window, not a jump, and the blocks in the boxes keep their memory. Asked in every pair, so also in the second or third picture of a fade; step 5 uses the boxes too. Measured: 0 of 288 real jump pairs of `wild_boar_land` taken for a window, with 65 % two [M, DES-B1-F3]; 70 % and not 72 %, because windows in a clear view gave boxes 72 to 74 % full [M, DES-B1R3] and 70 % still takes none of the 288; the Lie Detector's test window (767x597, inside still, camera still) 12 of 12, without this rule 0 of 12 [M, ADJ273]. ADJ273 had 75 %: then 2 of 34 windows of this size (dark, 0.5 s fade, boxes 74 % full) were taken for a jump although nothing was undecided, with 72 % none [M, DES-B1-F3]. A window over everything also covers the minimap and is caught by `anchor_ok`. After a hole (more than 0.5 s between two pictures) `new` counts only blocks that show another scene (2.5, rule 5), and a jump takes 75 % [F] of the picture instead of 45 % (B1b-U2a-5): clouds that touch a big window spoil its box, and 4 of 225 windows of 767x597 were taken for a jump after 2 to 3 s. There at most 61 % of the picture was new; another place mostly gives 90 %.
5. *Waiting for a new memory.* After a jump all not `still` blocks, and in a scroll (`d` not (0, 0)) with more than 20 % of the unmasked blocks `new` outside the boxes of rule 4 (there are no boxes when its three conditions do not hold), a *poor scroll*, those `new` blocks, lose their memory and get a new one only after 1.0 s **and** two calm pictures. Never while the camera stands still (`d` = (0, 0) and no jump).

### 2.4 Evidence per block

- `C`, the memory: the last calm look of this place. It moves with the world (`C` and its validity are shifted by `d`). A block enters it when it has no valid memory and is `still` (after step 5 of 2.3 only when its wait is over); when it is `moved` or `out`, except in a jump; or when it has been still for 3.0 s [F] outside every overlay and every region under rule 1 of 2.5 (small new things that stay, a resting monster).
- `since`: when the block took its present look, compared with the look at that moment (`L`), so that slow fog does not count as still for ever. `came_new`: its class was `new` at `since`.

A block is **evidence** when it fulfils rule 1 or rule 5 with valid memory (it differs from the memory and, for rule 1, `came_new`), or rule 2, which needs none. Rules 3 and 4 limit them:
1. it is `still` now;
2. (*fixed while the world moves*) in a pair with `d` of at least 16 game px it was `still`, has texture (it would have changed under `d`), and its look differs from the look of this place in the first picture of the watch. Two such pairs, or one with 32 px. It catches what opened in a jump or a poor pair, at the next movement of the camera. In Hong's farming play the camera moves enough for this within 1.4 s in 20 % of the time, on plain walks in 90 to 96 % [M, DES-B1R2]. **The only rule that finds a window without a known look which opens while the camera jumps or just after a scroll. U2a-2 writes and tests it before the constants are touched**;
3. evidence from a pair with a scroll counts only when at least 80 % [F] of the unmasked blocks outside the region were explained. Else it does not count: in such a pair every block that is `still`, outside every overlay, differs from its valid memory, `came_new`, and has stood there for more than 1.0 s (`since`) loses its memory and waits as in step 5 of 2.3; rule 2 decides later. (Step 5 alone takes only `new` blocks, and these are `still`. Younger ones keep their memory, so a window that opened just before the scroll is not lost.) Reason: the false windows date from such pairs [R]; the last one, 00409, was a sky that stands still while the memory moves with the world [M, DES-B1R3];
4. blocks of rule 2 count together only when their `since` lies within one picture of each other, because a fixed sky that a scroll uncovers comes piece by piece and a window does not;
5. (*fading*) the difference to the memory points the same way in three pictures in a row (normalised product of neighbouring differences at least 0.9 [F]) and does not shrink. `came_new` is not asked for it, and a block that fulfilled it counts as `came_new` from then on; a look that only resembles the memory never rewrites `C`. Reason: a slow fade changes a block so little per picture that it counts as `still` all the time, and a memory that follows it would never differ [M, DES-B1-F4, 4 of 4 windows]. A fade is exactly this: picture = memory + a x (window - memory) with a rising; skill effects and monsters are not. Such a window is tracked from its third picture on and listed when its look has held for 2 pictures (`FADE_RESTS`), about 0.4 s after it stands: a cloud never comes to rest.

### 2.5 From blocks to overlays, ages, life

1. **Region.** Slide a box of 11 x 8 blocks (200 x 150 px less one block of tolerance) over the evidence. Where at least 80 % [F] of its blocks are evidence it is a core; the union of overlapping or touching cores is one region, its box is the box of that union. Changed blocks beside a window neither join it nor thin it out: windows are 82 to 94 % full of evidence, the false ones were 45 to 58 % [R]. *Frame rule*, for a window with a moving inside and a still border of at least one block (16 px): a box of at least 12 x 9 blocks whose outermost ring is at least 70 % [F] evidence, no side under 50 %, is a region too. It does not find the Lie Detector, whose side borders are 10 to 11 px wide [C, ADJ273]; its title does (2.7). Masked blocks: 2.6. Outer rows and columns of a region's box that hold no evidence block are cut off, after the core test. Else a skill effect just above the bars reaches the HP bar's place and holds the keys at once (B1a, `HudWatch.step`; test `test_effect_above_the_bars_does_not_reach_them`: evidence in block rows 36 to 43, nothing in row 44, the box ends at y 704).
2. **Listed from its second picture on.** One picture cannot tell a window from a skill effect. `first_seen_ns` is then set back (3), so no reader loses anything: `may_press` sees it in the second of its two pictures with the age of the time between them, and the ages 0.4 s and 1.0 s run from the first picture. A window that fades in is listed later (rule 5 of 2.4), so `may_press` can still say yes on the first two pictures at full strength (B6a 2.10, ADJ298). The words of §4.1 and §4.11 change (W1).
3. **Age.** `D` = present look minus memory in the region. Going back through the ring, a picture still shows the window when its own difference to the memory is at least 0.15 of `D` in size and correlates with it by at least 0.4; the oldest such picture without a break gives `first_seen_ns`. A region in which most evidence comes from rule 2 has no `D`: its `first_seen_ns` is the median `since` of its rule 2 blocks. So a window that opened 3 s ago is a cause at once when it is found. In a hole (more than 0.5 s [F] between two neighbouring pictures: rune burst, restart) it is the first picture after the hole, unless the picture before the hole already shows it.
4. **One window stays one overlay.** A region that overlaps an overlay of the picture before by at least 0.3 of the smaller one keeps its `first_seen_ns`; two that merge keep the older. The box is that of the newest region. (B1b-U2a-4) What may still be a cloud (it fades in and has not come to rest) makes a window beside it neither larger nor older: the window's region is made from the calm blocks alone, and a cloud passes on its age only when the two boxes share at least 0.5 [F] of the box round both, which is a window that was fading in.
5. **Leaves the list** when at least half of its blocks look like the memory again, or `moved`, or `out`; or when it has shown no region under rule 1 for 3 pictures in a row. While its look changes it stays listed for these 3 pictures, with its age. That an overlay has left the list does not say that the window has closed, so no reader takes a stop back because of it (B6a 2.3, ADJ293).
   *A window that closes gives the world free (B1b-U2a-4).* All its blocks change at once, as when a window comes, and where clouds have drifted on they differ from the memory. So each overlay keeps the picture before it (after a scroll: the memory). The overlay has gone when at most 0.35 [F] of its largest mean square difference to that picture in the ring is left, and that picture is seen again: correlation of at least 0.60 [F] over the whole place, or in half of its blocks over 3 x 3 blocks. Then it leaves the list at once, its age is passed on to nothing, and the blocks that show the world again are not new. Blocks that show something else keep what they are: a smaller window in the place of the old one is found.
   *After a hole* (more than 0.5 s between two pictures) every cloud has drifted on at once. A block that shows the scene of the picture before (correlation of at least 0.60 over 3 x 3 blocks, with at least 0.6 [F] of its contrast) is not new then. This is asked before the jump (2.3, rule 4): counted as new, the drifted clouds make a jump of a big window, its place loses its memory and the window is learned as the world (B1b-U2a-5). Behind heavy clouds some places do not show their scene again although nothing opened there; these tatters were listed for up to 4 s (made clouds 0.4 strong at 50 px/s). So when more than 45 % of the picture has changed over the hole, only what fills a square of 8 x 8 blocks [F] is new: a solid window of 200 x 150 px holds one of 9, the tatters had at most 7 (B1b-U2a-5b). A place of one colour (it varies by less than 1.0 [F] grey level squared) has no scene to compare: it is the same only when it still has one colour and is as bright within 10 levels. So a window that opens in a hole and lets more than 0.6 of a patterned world through may be missed; the rune panel has its call.
6. The memory under an overlay is frozen while it is listed.
7. The first picture of the watch gives the memory for all blocks. So a window that is open at the start is not found (only a Lie Detector is, by its title): the agent's look before the start covers that (§3.1). `HudWatch` must have looked for 1.0 s before step b passes; that rule is B6a's.

**Worst delay** at 0.2 s: opened at once: listed 0.2 s after the first picture that shows it, held from 0.4 s, cause at 1.0 to 1.2 s. Faded in over 1 s: listed at about 0.4 to 0.6 s, cause at 1.2 to 1.4 s [I]. Measured without rule 5: up to 1.2 s in the clearer stream, 1.6 s in the other, and with the dense core at most 1.5 s in ff2 [R]; at the real pace the 1.5 s of §7 are **not shown yet**; U2a-2 shows them on made and saved pictures, U5 on real play, both for the windows of bars (a) and (b) below.

**How fast a window must be found: three bars** (ruled on DES-B1R2-D1, `notes/ADJ273.md`). 1.5 s for every window cannot be reached, whatever the constants: a window that opens just after a jump has nothing under it that it could differ from (2.1). So the bar depends on the window and on what the finder knows about its place. U2a-2 and U5 use all three, B6a 2.10 the first two:

| | Window | Found by | Bar |
|---|---|---|---|
| (a) | the Lie Detector's warning and its test, whenever they open | their title (2.7), looked for in every picture | each a cause within 1.5 s |
| (b) | every other solid window of 200x150, 400x300 and 767x597 (inside still) that opens in a *clear view*: `undecided` is False in the picture before, in its first one and in every one until it stands at full strength, **asked on the same pictures without the window** | 2.3 to 2.5 | each a cause within 1.5 s |
| (c) | the rest of 200x150 and 400x300: opened in or soon after a jump or a poor scroll, or still fading in when one comes | rule 2 of 2.4, at the next movement of the camera | while she walks at least 8 of 10 [F] a cause within 10 s; while she stands there is none, because nothing can tell before the camera moves |

Why until full strength: a jump takes the memory of every block that is not `still`, and a window that is fading in is not `still`. In made play, where she began to move within 2 s after the opening, 133 of 276 fading windows were missed although their first picture was clear, and 0 of 138 that opened at once; with the view clear until full strength 6 of 126 [M, DES-B1R3, without rule 5 of 2.4]. A fading window that a jump catches fares like one that opens at once in that same jump: of the small ones 27 and 28 of 34 were a cause within 10 s while the camera went on moving, 8 and 0 of 22 when it mostly stood [M, DES-B1-F4; only 9 openings].
**What the frozen finder reaches (judged once, made play, B1b-U2a-3-5 and its review).** Bar (a) is met with the known title: 108 of 108. Bar (b) is met before a standing camera, but for 3 of 77 windows with a 1.0 s fade. **With a moving camera it is not met for windows that fade in**, also in a clear view: 75 of 90 within 1.5 s with a 0.5 s fade, 26 of 72 with a 1.0 s fade. ADJ294 accepts these late finds for a run that Hong watches, and for no other (H249, H252). Bar (c) is met: 88 of 88, 108 of 108 and 125 of 126 within 10 s. False windows: 0 in 42 minutes of real play, nearly all with a standing camera and no skills. "0 clouds in 5 minutes" was measured on the three recordings of Wild Pig Land on which `FADE_RESTS` was chosen, so it is a check and no result on new pictures.

The time runs from the first picture that shows a change, after a hole from the first picture after it. Under a window of (c) her keys go on for some seconds, at worst until she next walks (F2, accepted). An unknown window as big as 767x597 that opens like (c) has no bar, because it is mostly missed (2.1); only the Lie Detector is known to be that big [I], and it has its title. **Gap: a Lie Detector that looks different is not noticed.** When its title on Hong's client is not the one of the screenshots, bar (a) does not hold, no test here can show it, and her keys can go on through the whole test, in a run that nobody watches too (2.7, "What is not proved"; U5, "What it decides"). A window over the minimap or the bars is found by `anchor_ok` (B1a), her death by HP 0, another program in front by the title bar: these three wait for no memory and have B6a's times.
`undecided(box: Box) -> bool`, `box` in screen px like `Overlay.box`: True when the last pair was a jump or a poor scroll (2.3, step 5), or when less than 80 % of the blocks in `box` have a valid memory. Only tests, U5 and the covered-window test ask it, always on a second finder that gets the same pictures **without** the window: else a finder that wrongly takes the window for a jump would call its own miss undecided. No reader of a run asks it.

**Not anchored.** The finder goes on at the last place. At the first picture without the anchor it keeps a copy of the search and of the ring (1.6 ms) and looks on. When the anchor comes back, at the same or at another `origin`, and one of the pictures between did not show the game as it stood (under 75 % of the free blocks the same as in the picture right before it), search and ring go back to the copy and the pictures between are dropped: what covered the game, or the desktop behind its old place, never counts as a window, and a window that opened behind the cover is found. When all of them showed the game, only a reading had failed, and the finder looks on with what it has. The list of overlays and the title never go back.

**The first time the game is in front.** At the first picture whose title bar is active (2.9) the search starts again, with an empty list and an empty ring, once per watch: what lay over the game before the click (a terminal, a browser) is gone, and the game it gives free is no window. A window of the game that stands open at that moment is not found, as under rule 7; the title search forgets nothing.

**Frozen (B1b-U2a-4, before its judging).** WORLD_LEFT 0.35, WORLD_ALIKE 0.60, WORLD_KEEPS 0.6, SAME_CLOUD 0.5, HOLDS_NS 0.4 s, CHAT_ALIKE 0.85, ARROWS_LARGEST 480 x 130; every other constant as in B1b-U2a-3-5. **Frozen again (B1b-U2a-5, before its judging):** the same, and NO_PATTERN 1.0, JUMP_HOLE 0.75 and SOLID 8. 71aec59 was judged against it and not taken (ADJ301). A change after the judging is a decision and needs new play.
**Judged once on new play (B1b-U2a-4; the finder of 99006c0 -> the frozen one).** Closing windows that came back as a window: 5 of 48 -> 0 of 48 (new pictures of the recordings, clouds). Rune visits ended by `unknown_window`: 14 of 48 -> 0 of 48. Made play with a living HUD, 13.3 minutes: false windows of 1.0 s or older 79 -> 67 (57 of the 67 under a sky that never moves; with a chat line every 0.6 s 31 -> 21); touching the chat box 8 -> 4 of the 66 and 62 whose boxes were printed. Real windows found within 5 s: 486 of 521 -> 486 of 521; within 1.5 s 410 -> 408. **Later than before: 4 openings, all fading in over 1.0 s while the camera moves**, by 0.2 to 0.6 s, three of them the Lie Detector's warning by the search alone (its title is untouched); `CHAT_ALIKE` does it. Accepted for every run (ADJ298): by the code as read it is the end of the run that comes later, not the finding (only the later end was measured). Time per look: unchanged.

**Judged once: finder 40679b2, before the last mend of its rule after a hole (B1b-U2a-5b and 5c).** 37d557f -> 40679b2, raw. The cases with a hole have to be judged again for the mended finder. A = Hong's play of 2026-12-24 (`20261224-090845-pig-hong-plays`, pictures 0 to 990), B = the same recording: 990 to 1676 as recorded, 60 to 260 with a part painted one colour, 760 to 960 with made clouds. "A window opens in a hole" counts it found when it is listed 1.0 s old within the 26 pictures after the hole (about 5 s), in brackets within 1.5 s; solid = full strength, see-through = 0.6 and less; moved or stands = the camera over the hole.

| window that opens in a hole | A | B as recorded | B one colour | B clouds |
|---|---|---|---|---|
| moved, 767x597 solid | 75 (41) -> 80 (56) of 87 | 78 (54) -> 77 (69) of 87 | | |
| moved, 767x597 see-through | 14 (11) -> 21 (18) of 87 | 13 (7) -> 25 (17) of 87 | | |
| moved, smaller solid | 137 (107) -> 142 (115) of 150 | 48 (22) -> 62 (48) of 84 | | |
| moved, smaller see-through | 8 (7) -> 10 (9) of 150 | 2 (2) -> 13 (13) of 84 | | |
| stands, 767x597 solid | 21 (21) -> 45 (39) of 45 | 21 (12) -> 21 (12) of 21 | 19 (6) -> 30 (29) of 30 | 21 (15) -> 24 (21) of 24 |
| stands, 767x597 see-through | 18 (18) -> 44 (42) of 45 | 15 (11) -> 18 (12) of 21 | 23 (10) -> 30 (30) of 30 | 24 (20) -> 24 (21) of 24 |
| stands, smaller solid | 60 (55) -> 69 (64) of 69 | 33 (28) -> 33 (28) of 33 | 22 (14) -> 30 (30) of 30 | 36 (30) -> 36 (30) of 36 |
| stands, smaller see-through | 55 (48) -> 61 (53) of 69 | 26 (24) -> 26 (24) of 33 | 22 (14) -> 30 (30) of 30 | 35 (29) -> 35 (29) of 36 |

Found by 37d557f and missed by 40679b2: 8 cases, 6 solid windows and 2 see-through (noise 0.4). A: picture 484 (200x150, light, hole 1.2 s), 505 (767x597, light, 2.0 s). B as recorded, all 767x597: 1025 (light, 1.2 s), 1516 (noise 0.4, 1.0 s), 1551 (dark, light, noise, noise 0.4, 1.6 s). Found later than 1.5 s where 37d557f was in time: 4, all 767x597 in B: 1032 (dark, light: 1.7 s), 1228 (noise 0.4: 2.3 s), 1404 (light: 1.9 s). One colour and clouds: none lost, none later. The other way round, found by 40679b2 only: 86, 45, 34 and 3 cases in the four columns.

False windows of 1.0 s, by picture (the same in both finders unless said):

| | A | B as recorded | B one colour | B clouds |
|---|---|---|---|---|
| nothing opens in the hole | 9 -> 10: 407 414 421 449 793 800 807 814 821; **only 40679b2: 428** (hole 0.7 s) | 10 -> 8: 1411 1418 1509 1516 1523 1530 1572 1579; only 37d557f: 1537 1544 | 5: 81 179 186 193 200 | 5: 865 872 879 886 914 |
| another map after a jump | 910 (0.2 and 1.2 s); **only 40679b2: 25** (1.2 s) | not asked | not asked | not asked |
| a closed window comes back | 9 of 117: 45 241 410 417 452 684 803 810 866 | 13 -> 12 of 74: 1084 1182 1203 1414 1428 1505 1519 1526 1540 1568 1575 1582; only 37d557f: 1533 | 4 of 20: 182 189 196 203 | 5 of 20: 791 798 868 875 882 |
| windows of 1.0 s in the play alone | 3 -> 3 | 4 -> 2 (the lists differ in 15 of 308 pictures) | 1 -> 1 | 1 -> 1 |

A smaller window in a closed one's place found: A 111 -> 111 of 117, B 70 -> 70 of 74, one colour 19 -> 20 of 20, clouds 20 -> 20 of 20. Windows that open with no hole (`judge_open.py open 10 5 5108`: made worlds from the older recordings, not Hong's of that day): moving camera 186 -> 186 within 1.5 s and 253 -> 253 within 5 s of 272, standing 94 -> 94 of 94, every row equal (left out for a false window of either finder: 28 and 56). Time per look (rune pictures, median / 95th, ms): without the title 18 / 53 -> 18 / 51, with it 35 / 72 -> 35 / 71, the same lists. Not run on 40679b2: B6a-5b's covered-window command. On B1b-U2a-4's judging above: patch-check 340 to 520 had been played before that finder was frozen.
**Judged once: the frozen finder 71aec59 (B1b-U2a-6 and 6b).** The finder in use is 40679b2 (ADJ301): it finds more of the large solid windows in time after a hole, and a solid window that it loses in a hole of about 1 s (LOOK17-F I-1) is accepted. 37d557f, 40679b2 and 71aec59 on the same cases, raw. Hong's recording (A above) had been judged with 40679b2 already, so these are new openings (seeds 6101 to 6107, holes at pictures n % 7 = 4, jumps at n % 25 = 12), not new play. Seven parts: 1 to 5 are the whole recording as recorded (its 1628 pictures with the anchor), 6 is pictures 500 to 700 with a part painted one colour, 7 is 1180 to 1380 with made clouds. Closings were not asked: the mend acts only in a picture after a hole. The table is the sum of the seven. Each cell is **found / lost / of the found, later than 1.5 s**; found = listed 1.0 s old within the 26 pictures after the hole (about 5 s). Solid = full strength, see-through = 0.6 and less; moved or stands = the camera over the hole; 767x597 is the bot test's size.

| window that opens in a hole | openings | 37d557f | 40679b2 | 71aec59 |
|---|---|---|---|---|
| **moved, 767x597 solid** | 144 | 125 / 19 / 33 | 128 / 16 / 18 | 124 / 20 / 27 |
| moved, 767x597 see-through | 144 | 24 / 120 / 7 | 30 / 114 / 7 | 29 / 115 / 7 |
| moved, 448x395 solid | 78 | 62 / 16 / 27 | 64 / 14 / 23 | 67 / 11 / 25 |
| moved, 448x395 see-through | 78 | 7 / 71 / 0 | 8 / 70 / 0 | 14 / 64 / 0 |
| moved, 400x300 solid | 87 | 76 / 11 / 27 | 81 / 6 / 20 | 84 / 3 / 21 |
| moved, 400x300 see-through | 87 | 0 / 87 / 0 | 3 / 84 / 0 | 3 / 84 / 0 |
| moved, 200x150 solid | 84 | 58 / 26 / 23 | 61 / 23 / 18 | 61 / 23 / 20 |
| moved, 200x150 see-through | 84 | 0 / 84 / 0 | 0 / 84 / 0 | 0 / 84 / 0 |
| **stands, 767x597 solid** | 117 | 78 / 39 / 13 | 117 / 0 / 15 | 117 / 0 / 15 |
| stands, 767x597 see-through | 117 | 69 / 48 / 9 | 115 / 2 / 10 | 114 / 3 / 10 |
| stands, 448x395 solid | 66 | 34 / 32 / 5 | 64 / 2 / 3 | 64 / 2 / 3 |
| stands, 448x395 see-through | 66 | 30 / 36 / 3 | 63 / 3 / 3 | 63 / 3 / 3 |
| stands, 400x300 solid | 57 | 44 / 13 / 8 | 57 / 0 / 8 | 57 / 0 / 8 |
| stands, 400x300 see-through | 57 | 40 / 17 / 8 | 54 / 3 / 7 | 54 / 3 / 7 |
| stands, 200x150 solid | 48 | 35 / 13 / 5 | 42 / 6 / 4 | 42 / 6 / 4 |
| stands, 200x150 see-through | 48 | 32 / 16 / 3 | 38 / 10 / 2 | 39 / 9 / 2 |
| all solid | 681 | 512 / 169 / 141 | 614 / 67 / 109 | 616 / 65 / 123 |
| all see-through | 681 | 202 / 479 / 30 | 311 / 370 / 29 | 316 / 365 / 29 |

Case by case: 71aec59 loses 9 openings that 40679b2 finds (4 solid, all 767x597: picture 81, light, hole 0.7 s, and 797, dark, light and noise, 1.2 s; 5 see-through: three at 797, one at 1583, one at 1324 in part 7) and 1 that 37d557f finds (1015, 767x597 light, 0.7 s). It finds 16 that 40679b2 loses (6 solid, none 767x597) and 219 that 37d557f loses (105 solid, 39 of them 767x597). It is later than 1.5 s where 40679b2 was in time on 18 (16 solid, 9 of them 767x597) and where 37d557f was in time on 1 (881, 767x597 noise, 1.2 s); the other way round 3 (40679b2) and 33 (37d557f).

| false windows of 1.0 s | 37d557f | 40679b2 | 71aec59 |
|---|---|---|---|
| nothing opens in the hole, moved (131 holes) | 13 | 14 | 15 |
| nothing opens in the hole, stands (96 holes) | 23 | 21 | 24 |
| of these two rows: not in the play without the hole | 4 | 3 | 4 |
| another map after a jump of 0.2 s (54) | 2 | 1 | 1 |
| another map after a jump of 1.2 s (54) | 2 | 6 | 1 |
| windows in the play alone, summed over the parts | 26 | 24 | 25 |

The covered-window command of B6a-5b (`covered_window.py` of p2-b6a5b at aad6f3f with this finder, patch-check, 3 start points): exit 0, "EVERY CASE SEEN"; 324 cases at each point, missed 6, 7 and 6, not judged 0. All 19 misses are 200x150 see-through cases, which do not decide.

**How often a hole alone gives a window (71aec59, counting only).** 74 places of Hong's play, nothing opens, holes of 0.5, 0.75, 1, 1.5, 2, 3 and 5 s: a window is listed after the hole at 4, 5, 5, 5, 8, 9 and 10 of them; only because of the hole at 0, 1, 1, 0, 2, 2 and 3. The shortest such hole: 0.75 s asked, 0.83 s real (picture 1416; the window is 1.0 s old 4.4 s after the hole). The judging above has two at 0.7 s asked, the shortest it asked (474, 1555). Gaps between two pictures with the anchor in the recordings (4 pictures a second): none over 0.5 s in farm1-a (36 pictures; that run was refused at its start), patch-check (3.0 minutes) and screen_cost run-3 and run-6 (1.0 minute each); in Hong's play (6.8 minutes) 34 gaps of 0.83 s or more, the longest 3.95 s. These are gaps of the recording, not of a farm loop's looks: no recording of a farm run that got past its start exists. The same play as recorded, without made holes: 4 windows reach 1.0 s, at pictures 982 and 1539 (a skill's help box is open there), 1595 (the MULTIKILL banner) and 1210 (no window to be seen).

### 2.6 Masks

`HudLayout` gets a field `masks`: `{"all": [...], "<class_key>": [...]}` in `gms_hud.json`; `for_class` keeps `all` and that class's. Checked by `load_layout`: at most 15 % of 1366x768.

| Mask (game px) | Key | Share |
|---|---|---|
| chat box (0, 632, 316, 724) | all | 2.8 % |
| quickslots (806, 688, 1366, 756) | all | 3.6 % |
| buff icons (1240, 0, 1366, 40); grows with what recordings show, up to (966, 0, 1366, 70) | all | 0.5 %, at most 2.7 % |
| gauges (63, 310, 208, 535) | kanna | 3.1 % |

The bars, the menu row, the level and the minimap are **not** masked: they stand still, and a window over them must be found also when the minimap's border stays free. Dots on the minimap are far below the size limit.
**A masked block is weak, not blind:** it is evidence like any other for the shape of a region, but a region needs at least 20 [F] evidence blocks outside all masks. A 200 x 150 window over the gauges still has about 27 outside, over the chat box about 36. So while the camera stands no window of that size can hide in a mask (26 of 26 openings found within 1.5 s at each mask [M, B1b-U2b-2b]). While it moves some are found later or not at all: within 1.5 s 26 of 26 over the chat box, 24 over the quickslots, 20 over the buff icons, 18 over the gauges. A busy chat box alone (height 92) never makes one, but with a strip of sky above it it can: with a new line every 0.6 s, a moving camera and a sky that never moves, 11 more false windows of 1.0 s or older in 8 x 50 s of made play, none with a line every 3 s. Mended by B1b-U2a-4: under a tracked overlay a masked block that did not fade in counts only when it took its look at most 0.4 s [F] before or after the overlay's `first_seen_ns` (a chat goes on changing, a window keeps its look), an overlay that loses at least 20 blocks so has no 3 pictures of grace, and in a region that lies mostly under masks, with fewer than 70 blocks outside them, an older picture shows the window only when the differences of the masked blocks correlate by 0.85 [F] instead of 0.4 (rule 3 of 2.5): the older lines of a chat are a little like the new ones. What lies under a mask does not move with the world: its memory stays where it is in a scroll and is not lost in a jump, rule 2 of 2.4 is not asked there, and the shares of 2.3 leave it out.
Whisper lines (O20): the finder names nothing `whisper` before M14 has shown the colour. Then one reader is added that looks in the chat mask for that colour; not part of P1.

### 2.7 Known windows (`assets/hud/windows.json`)

Entry: `name`, `kind` (`known` or `death`), `size`, `look` and `mask` (PNG; the mask holds the pixels that were the same in every picture the entry was learned from), `seen_at` (boxes, for the reader only), `recording`, `added`. A listed overlay gets the entry's kind and name when
- the look is found inside its box grown by 24 px: at least 90 % of the masked pixels within 24 levels in every channel (B1a's rule for the landmark), on the full-size colour cut, and
- at most 10 % of the overlay's area lies outside the found place. So a second window beside or over a known one is unknown.
It is asked again in every picture; when it fails, the overlay is `unknown` again **with its old age**. Matching runs only while something is listed (about 5 to 10 ms [I]).

*As built (B1b-U3).* In the pictures in which the finder shows no region and only keeps the overlay listed (rule 5 of 2.5, at most 3), nothing is asked and the overlay keeps its name: the MULTIKILL banner stands up to 1.2 s and then fades out, and asked there it was unknown with an age over 1.0 s. The search reaches 24 px round the overlay, and further where the look is larger than the overlay. `learn` takes pictures of several times, not those of one stand: under a camera that stands the world would get into the mask. The look is searched on the half-size grey picture and judged at full size, with the same 90 % and 24 levels, on the nine places round the find: 4 to 12 ms where a notice stands, 23 ms where none of four entries fits (before: 18 to 26 ms, and 77 ms with three) [M].
The curse notice has **no entry**. Two were made (stage 1 "50%" and stage 4 "100%"; its frame is as wide as its text) and taken out again (B1b-U3R): most of their masked px lie in the left 300 px, so a window of 200x150 to 300x160 px over the right part left 90 % in sight and was `known` for as long as the notice stood (minutes); under the notice any window of up to 400x160 px. They saved no run either: the finder lists the real notice in no picture we have (see-through, band 70 px high); pasted in solid it was listed in 2 to 3 of 24 plays, only together with a strip under it, which fails the 10 % (B1b-U3-D2: that rule stays). `learn` now refuses an entry over which a 200x150 window could lie so. What would bring an entry back: pictures of a real run (the next one is pig-1) in which the finder lists the notice and that ends the run. Then it needs a rule that tells a window that opens later from the notice that already stood there, and D2 is asked again (H263).
The command: `python -m src.screen.windows learn <recording> --at <s> <s> <s> ... --box X1 Y1 X2 Y2 --name <name> [--kind death]`, exit 2 with the reason when it refuses, also when the Lie Detector's screenshots are not on this PC.

`learn` makes an entry from a recording: it cuts the box in all pictures in which the overlay stands, builds the mask, refuses when fewer than 3 pictures or fewer than 1,500 masked pixels remain, when the look has no texture (standard deviation under 10), or when the entry matches either Lie Detector picture (as it is) or any other entry. The agent that learns it writes in one line what the window is; a window whose text is not a notice of the game known by name is never learned (H186's list is the measure).
First entry wanted (dropped, see "As built" above): the notice of the rune curse ("Free the rune and lift the Elite Boss curse! Curse Stage 4 ..."), about (350, 150, 1000, 285) in `wild_boar_land` 00100 [M, one picture]. Its text changes with the stage, so the mask holds the frame and the icon only. Next: whatever the first recordings bring (level-up, quest, event).
**Death window:** the same file, `kind = "death"`; empty until M11. `WindowLook.death_window` = an overlay of that kind in this picture. Until then the printed 0 of HP decides (B1a), and the death window is an unknown window, which also ends the run.

**The Lie Detector by its title** (ruled; `notes/ADJ273.md`). Its warning (448x395, lower right, "The Lie Detector Mini-game will start in 4 sec.", with a countdown) and its test (767x597, in the middle, played with the mouse) both carry the title LIE DETECTOR in the same letters. **Every picture is searched for it over the whole game picture, masks included, whatever the camera does, anchored or not; no memory is needed.**
- *Template:* `assets/hud/lie_detector_title.png`, 86x16 px: rows 130 to 146, columns 136 to 222 of `gh-easymaple-lie_detector_in_progress_screen.png`.
- *Found* = `TM_CCOEFF_NORMED` of at least 0.7 [M, B1b-U2a-1R: at most 0.65 in 3,376 pictures without it]: at full size on the green channel, or at half size on `g` of 2.2, which needs no second picture. At half size four crops of 84x14 px are needed (cut 0 or 1 px further right and down, each halved like `g`), because a crop fits only at the same odd or even place as the window (else 0.55).
- *Overlay:* kind `unknown`, name `lie_detector`, box = the title's place, listed from its second picture on. One picture without it is passed over; two in a row end it. `first_seen_ns` = its first picture. For a window that fades in this is set back, as in rule 3 of 2.5: going back through the ring, an older picture counts too as long as the same crop at the same place still gives at least 0.3 [F].
- *It has a life of its own.* It never becomes `known`, `death` or `rune_panel`. It does not merge with a region of 2.5 (both may be listed for one window), and the return to the copy (2.5, "Not anchored") does not touch it.

| Question | Answer |
|---|---|
| The title of one screenshot looked up in the other | 0.994 [M, ADJ273] |
| Pasted into 101 pictures | at least 0.994, on JPEG 70 at least 0.986 [M, ADJ273]; at half size at least 0.99 at all four odd and even places [M, DES-B1-F3] |
| Pictures without it | at most 0.527 in 1,507 at full size [M, ADJ273]; at most 0.555 in 377 at half size with the four crops [M, DES-B1-F3] |
| Fading in, one picture every 0.2 s: a cause after | 0.5 s fade: at most 1.2 s; 1.0 s fade: at most 1.4 s, 0 of 2,520 later than 1.5 s. Without the setting back 995 of these 2,520 are later than 1.5 s (up to 1.8 s) [M, DES-B1-F3] |
| Time | 29 ms at full size, 10 to 18 ms for the four crops at half size, both while other agents used the PC [M] |
| What the rules of 2.3 to 2.5 do with the same windows: a cause within 1.5 s | test, camera and field still: 12 of 12 with the exception of 2.3, rule 4, else 0; test with a drifting field: 0 of 52; warning: 12 of 12 with a still camera, 9 of 40 with a moving one [M, ADJ273] |
| The same without the title after the cloud mend (9380421, tuning play, few openings) | test, camera still: at once 6 of 6 within 1.5 s; 1 s fade 2 of 6, 5 of 6 by 2.2 s, the sixth not by 2.4 s, where the measurement ended. Test, camera moving: 0 of 24. Warning: camera still 12 of 12, moving 12 of 12 at once and 1 of 12 with a 1 s fade [M, B1b-U2a-3, counted again in ADJ294]. Judged after the freeze: test, camera still, at once 12 of 12, 1 s fade 6 of 13 (5 not within 5 s), camera moving 0 of 60; warning, camera still 26 of 26, moving 30 of 30 at once and 3 of 30 with a 1 s fade (all 30 by 2.2 s) [M, B1b-U2a-3-5]. Accepted for a run Hong watches, not for one nobody watches (Part 4, U5, "What it decides") |

**What is not proved.** The title and both sizes come from two third-party screenshots. **Nobody has ever recorded a real Lie Detector on this client**, so nobody knows whether it looks like this here, how it opens, or whether its field moves; that the screenshots show today's version of the game is inferred (English text, level 294, today's buffs). Every number above is made by pasting these screenshots into our pictures and looking for their own title: it shows that the search works, not that it will know a real one. If the title looks different on Hong's client, only 2.3 to 2.5 are left: they find a big window when its inside stands still and it opens in a clear pair, and mostly miss it otherwise (2.1). Then her keys can go on during the whole test, she then fails it, is moved to another map, and the run ends there [I].
What the bot does at the first sight of one stays as designed: it lets go of the keys, ends the run as `unknown_window` and calls Hong with the sound and the message (F9 and §4.6 of the design, H172). **It never answers the test itself.** When Hong's client shows a real one for the first time, its title replaces the crop and its pictures become the test.

### 2.8 Rune panel

**The design's two numbers do not fit today's panel.** On Hong's own client (`wild_boar_land` 00268, 00270, 00285) [R]: a dark see-through band with the text, about 585 x 64 px at (391, 118, 976, 182), always in the middle, and under it the arrow field, 394 x 80 px at y 204 to 284, which moves sideways (x 526 to 920, 431 to 826). The panel model gives the arrow field only (398 to 411 x 92 to 96 px in `panels.csv`) [M]. Against the drawn whole that is an overlap of about 0.3 and an area of about 3 times [computed], not 0.5 and 1.3.
Rule in place of it (W2), with the box of the call as (x1, y1, x2, y2), w wide, h high, middle cx:
- *panel area* = (cx - 0.95 w, y1 - 1.9 h, cx + 0.95 w, y2 + 0.25 h), grown by 16 px on each side; all three panels above lie inside it with their text band;
- an overlay has the kind `rune_panel` until `until_ns` when at least 90 % of it lies in the panel area **and** its `first_seen_ns` is at most 0.3 s [F] after the call. The solver calls after it has seen the panel, so what opens later is another window, also inside the area.
  *The time of the call* is the `t_ns` of the first picture `look` gets after it, never a clock: so a replay gives the same answer.
  *After a rune burst.* A spinning arrow starts the burst right after the call, and the camera gives no picture for 1.2 s, so a panel that was not listed before is first seen late. It still counts (what B5a 2.4 needs: a hole that begins at most 0.6 s [F] after the call). When the hole follows the call at once, the first picture after the hole is the picture of the call. When it begins within 0.6 s after a call already taken up, an overlay whose `first_seen_ns` is the first picture after that hole counts too; a hole begins at the last picture before it. Without this the run would end 1.0 s later as `unknown_window`. The price: a window that opens inside the panel area during the burst is taken for the panel.
  *A box larger than 480 x 130 px is passed over* [F, B1b-U2a-4]: real ones are 394 to 411 x 80 to 96, and a wrong large one would hide every window inside its area for 12 s.
  *Listed again, or late.* The panel is see-through, falls off the list when something moves behind it, and is listed again, often with a `first_seen_ns` seconds after the call. So `look` keeps the picture of the call until `until_ns`. An overlay in the panel area counts as the panel also when that picture already shows it: by the test of 2.5, rule 3, with at least 0.5 [F] in size and in correlation (real panel 13 to 18 s after the call: 0.70 to 0.77 and 0.59 to 0.75 [M, DES-B1R2]). A window that opens after the call is not in that picture and stays `unknown`. The test cannot tell one dark window from another, so it ends when the panel has closed: when half [F] of the blocks in the area that the call's picture showed changed look like the world of then again. What has counted as the panel once stays it until `until_ns`, as long as it keeps its `first_seen_ns` and lies in the area: its arrows turn and are filled in, so its look goes away from the picture of the call;
- every other overlay stays `unknown`. The Lie Detector's test window is far larger than the area (767x597), its warning lies at the lower right, and the overlay of its title never becomes the panel, also not inside the area (2.7).
The panel is see-through, so with a moving background behind it the finder may never list it. For the panel that does no harm, because nobody needs it to be listed. In the three usable streams the prototype did not list it once although it opened there [M]; on Hong's own client it listed it at 00277, 00281, 00289 and 00345 [R]. So both happen, and the kind must be right when it is listed.
`expect` stores the call under a small lock; `look` takes it at its next picture and moves the box to game px by `cut.origin`. A new call replaces the old one. After `until_ns` a still listed panel is `unknown` with its old age: at once 1.0 s old, so the run ends; `until_ns` must therefore be long enough (M8).

### 2.9 Title bar: `title_active` (this settles O4 on pictures)

**Measured on all 1,507 pictures of the two recordings and the six of 2026-12-22 [M].** The game's title bar shows the difference clearly. Active: caption black (the 20 darkest pixels average 0), bar tinted by the wallpaper, for example BGR (249, 243, 241). Inactive: caption grey (97.8 to 98.4), bar exactly (243, 243, 243). No readable picture lies between. By the caption 463 pictures are active, 1,013 inactive and 31 unreadable or not the game (28 covered; in 00325 to 00327 another program's dark picture lies over it); the six of 2026-12-22 are inactive. In the inactive stretches her dot stays where it is, except in the longest one (00572 to 00999), where it drifts by a few px at a time between boars, which I read as knock-back [I].
These counts come from the median colour and the 20 darkest caption pixels (`t2.py`), before the reader was written. The steps below are the reader as built in U1 (`src/screen/title.py`); on the two recordings it gives 411 active, 761 inactive and 28 unreadable (Wild Boar Land), and 52, 252 and 3 (Fossil Foundry 2).
At a change the caption switches first and the tint follows up to one picture later (00385, 00566), so **the caption decides**, not the tint.

`read_title(rows, layout)`; `rows` = the 31 rows above the game picture; fields in `HudLayout`: `title_caption_box` (40, 1, 136, 18), `title_caption.png` (which pixels belong to the letters), `title_flat_box` (140, 4, 1180, 27), `title_states`.
1. Fewer than 31 rows: `None`.
2. `title_flat_box` is read in blocks of 20 px, beginning with the caption's bar colour: from one block to the next the colour changes by at most 4 levels, and at least 95 % of the pixels lie within 8 levels of their block's colour; else `None` (something lies over it). One median for the whole bar does not work: in the active bar of a JPEG picture taken at night only 87.9 % of the pixels lie within 2 levels of it.
3. The letter pixels must stand out from the bar like the stored shape (90 % of them darker than the bar by at least 30 % of the difference, the others not); else `None` (another program's title bar).
4. The caption level is the median of the pixels with at least 90 % ink (145 in every inactive picture; not the 20 darkest pixels of the measurement above). `title_states` = list of (bar level from, to, caption level from, to, active): (230, 255, 0, 40, true), (230, 255, 110, 175, false). None fits: `None`.
Dark window colours or another caption language give `None`, so a start is refused and no key goes out; a new row in `title_states` or a new caption shape is data. Works on the recorder's form, because the title rows are stored as PNG (B1a 2.8). Time under 1 ms [I].
A caption that turned inactive for one picture is one state with `False`; the 0.6 s are B6a's.

### 2.10 Keep rule for recordings (`python -m src.screen.record keep <folder> --windows <file>`)

Ruled: recordings stay in `data/`; once an hour is judged, only its clips are kept.
- *Input:* a JSON object `{"sha256", "hours", "windows": [{from_ns, to_ns, why}]}`, written by B6a's budget command after its verdict (W3); `keep` copies `sha256` and `hours` into `thinned`, because `src/screen` cannot compute a sum over files of `src/farm`.

| `why` | Clip |
|---|---|
| `alarm` | from 10 s before to 5 s after |
| `stop` | the last 60 s |
| `event` | every `true_events` stretch, 10 s before and 5 s after (real windows are the source of known windows and of tests that must stay found) |
| `overlay` | every unknown overlay of 0.4 s or older, 2 s before to 2 s after its life (one under 1.0 s holds her keys and is no alarm) |
| `rune` | from 5 s before each call in `expects.jsonl` to its `until_ns` (M8) |
| `unread` | `hp`, `exp`, `exp_points` or `level` `None` for 1.0 s or more while anchored: from 2 s before to 8 s after its beginning |

  Only `unread` and `overlay` are limited, to 40 clips per hour each, spread evenly [F]: together normally under 1 GB per hour [I]. The four others are kept whole.
- *What it does:* copies the records inside the clips to `kept-000001.hxp` and so on, `fsync`, reads them back and compares the count, writes `thinned` (time, clips, and `sha256` and `hours` from the input) into `session.json`, and only then deletes the `seg-` files. `expects.jsonl` stays whole. `load_pictures` reads `kept-` files like `seg-` files.
- *Refuses* (exit 2, nothing changed) when: the folder is not under `data/`; `session.json` has no end (still being written); no list, or one without `sha256`, `hours` or `windows`; already thinned with another list. `keep` does not know the needs-a-look file: B6a's command checks that this file does not name the recording's run before it writes the list.
- *When it runs:* never by itself. Order: judge; keep whole while C: has more than 12 GB [F] free; below that thin the oldest judged recording first. So the 12 GB of phase 1 stay whole, and only phase 2 needs it.
- **As built (B1b-U4, 2026-12-24).** `--windows` may be left out for a farm run: then the clips come from the run's own records, because a finished run has no list before somebody judged it. `alarm` = its `safety` lines; `overlay` = its `hold` lines, 3 s before to 2 s after, all of them (no limit of 40; a window of 0.4 to 1.0 s that no look of the engine met is not named there); `rune` = `expects.jsonl` and, from 5 s before its start to its end, every rune visit that `farm.jsonl` names, whatever its outcome (a trip that saw no panel is in no `expects.jsonl`; ruled after the review); `unread` = a number that its `hud` lines show as `None` for 1.0 s, at most 40 per hour. `sha256` is then null and `hours` 0. With a list its windows are kept as they are, and a farm run's rune visits too; `false_alarms` has already limited them. Added in both cases: the last 60 s, and one picture for each 10 s of the whole recording. One file `kept-000001.hxp` in place of several. `load_pictures` reads it only when `session.json` has `thinned`, and then no `seg-` file: so no crash leaves a mix. Also refused: a farm run without `stop.json`, or whose needs-a-look file names it (`keep` looks itself, the list may be older); a list with another recording's name or times; a full drive; a second `keep` at the same time. Also refused: a thinned recording whose copy is gone or short, because the old files left there may be the last ones. `thinned` holds `full_pace_hours` too, the hours of the whole recording, which the function of that name returns from then on. A run whose program was killed is refused for good and stays whole (ruled); the text says what one can do with it. The app does not call it (B1b-U4-D1).
- **What a thinned hour is worth:** §7 says that after a repair the whole set runs again. A thinned hour cannot run again as a whole. So its hours count only with the version of the readers that judged it (the sum B6a keeps anyway); after a change its clips run as tests and its hours are recorded anew.

### 2.11 When an input is missing or late

| What | Result |
|---|---|
| `cut=None` | empty look; the finder's state is unchanged |
| Hole between pictures (burst, restart) | the next picture is compared with the last one before the hole; `first_seen_ns` by rule 3 of 2.5; a jump (2.3) if the camera moved far |
| Pictures stop | no `look`; nothing gets older |
| Class unknown to the masks | only `all` |
| `windows.json` missing or broken | `HudWatch.start()` gives the `Failure` of `load_windows`; the run does not start |
| `lie_detector_title.png` missing or unreadable | `OverlayFinder(...)` raises `ValueError` with the file's name; `HudWatch.start()` gives it as its `Failure`, as for `windows.json`; the run does not start |
| `look` slower than the period | hud-watch skips pictures (B1a 2.7); ages stay right because they are picture times |
| Exception | B1a 2.7: `on_error`, `WATCH_DEAD` |

**Another class (H198):** the finder, the rules and the title reader name no class. A Night Lord (flash jump) needs one optional data entry, `masks["night_lord"]`, if its HUD shows something that comes and goes, and recordings of his stars and jumps for the budget, because effects differ by class.

## Part 3. Traps in the code

1. `HudWatch.expect` may be called on `route-run` while `look` runs: only the stored call is shared, under its own lock. Never hold it during `look`.
2. `GameCut.bgr` begins with the title rows; `game_y` can be smaller than 31. Box to screen px: `origin + (x, y)` with cut px, not game px.
3. `np.int32` values from OpenCV must be turned into `int` before they go into an `Overlay` (JSON of the farm log).
4. `cv2.connectedComponentsWithStats` counts label 0 as background; the closing must not join across the picture's edge (pad by 2).
5. `cv2.warpAffine` with `INTER_NEAREST` and whole px only: interpolation would blur the memory and make everything differ.
6. The run thread must not collect garbage (R1f §4): reuse the arrays; no reference cycles.
7. Test files made from the recordings must not show players' names, chat or Hong's other windows (B1a, trap 10). The two Lie Detector pictures are third-party files under the gitignored `data/`: tests with them are local and skip when missing, and a worktree has no `data/`; so each of them also runs on a made window that carries the committed PNG.
8. `tests/test_anti_cheat_names.py` reads comments and strings: do not write the names of the Windows calls that ask for the window in front, also not in the docstring of `title.py`.
9. `src.screen` stays a leaf: no import of B6a's paste helper (its unit 5b) from `src/screen`; `tests/` may use it once it exists.

## Part 4. Build plan

**U2a-1, then U2a-2, before every other unit of B1 to B9** (ruled when they were one unit, U2a; the title of 2.7 took it over 110k, so it is two now, one after the other, because both write `windows.py`). They wait for nothing: they get their pictures by fixed cuts, not by B1a's anchor, and do not touch `HudWatch`. B1a's U1 waits only for the three type files, U2a-1's first commit. Then U1, U2b, U3 after B1a's U3, and U4 after B1a's U4. U5 is the finder's test at the real pace.

| Unit | Waits for | Files | Size [I] |
|---|---|---|---|
| **U2a-1** | **nothing** | creates `src/screen/__init__.py`, `types.py`, `windows.py` (first commit, text below), then in `windows.py` `OverlayFinder` with the look-up of the title; `assets/hud/lie_detector_title.png`; `tests/screen/test_windows.py`, `tests/screen/window_pictures.py` | ~60k |
| **U2a-2** | **U2a-1** | `src/screen/windows.py` (2.2 to 2.5), `tests/screen/test_windows.py`, `window_pictures.py` | ~105k |
| U1 | B1a's U3 | `src/screen/title.py`, `layout.py`, `assets/hud/`, `tests/screen/test_title.py` | ~50k |
| U2b | U2a-2, U1 (`HudLayout.masks`, `read_title`), B1a's U3; for the command `play` also B1a's U4 (`load_pictures`) | `src/screen/windows.py`, `watch.py` (the default only), `tests/screen/test_windows.py`, `test_windows_watch.py` | ~70k |
| U3 | U2b; for the command `learn` also B1a's U4 | `src/screen/known_windows.py`, `windows.py` (`learn`, the kinds), `assets/hud/windows.json` with its PNG files, `tests/screen/test_known_windows.py` | ~70k |
| U4 | B1a's U4; for its second half U2b, U3 and a recording of B1a's U5 | `src/screen/record.py`, `src/screen/CLAUDE.md`, `tests/screen/test_keep.py` | ~80k |
| U5 | part A: B1a's U5, U2b, U3, B6a's 5a and 5b. Part B: the farm command and everything a start with nobody at the PC needs (its entry), and B9's T1 and T3 (`lasting`, for M13) | no source file; `data/farm/pictures/` and its `set.json`, a script in `scripts/full-bot/` | ~70k |

Tests in `tests/screen/`, written first; each fails because the name does not exist, unless said otherwise.

**U1. Title bar and masks.** Files: `title.py`, `layout.py` (`masks`, title fields), `assets/hud/`. Tests: `test_active_and_inactive_caption`; `test_change_picture_with_tint_but_grey_caption_is_inactive` (00385); `test_covered_title_is_none`; `test_other_programs_title_is_none`; `test_fewer_rows_is_none`; `test_masks_over_15_percent_refused`; `test_for_class_adds_only_its_masks`.
Done: green; a local slow run over all 1,513 pictures gives the counts of 2.9, every difference explained by eye. Not subtle. ~50k.

**U2. The finder. Subtle: timing, and a miss is a safety fault.** This is three agents' work.

**U2a-1: the three type files, the title of the Lie Detector (2.7, last part), and the test pictures.**
*First commit: these three files, exactly so.* B1a's U1 is built from them. They are §4.11 of the design and B1a 2.6 written out; only two comments of `Overlay` are new (W1, W6). When B1a's U1 is built first, its builder makes this commit, and U2a-1 only checks the files against this text.
`src/screen/__init__.py`: empty.
`src/screen/types.py`:
```python
"""Values that the screen readers share. Imports nothing of ours, because src.vision imports this module."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

Box = tuple[int, int, int, int]       # x1, y1, x2, y2; x2 and y2 exclusive


@dataclass(frozen=True)
class ScreenFrame:
    bgr: np.ndarray                   # BGR, the whole captured monitor; nobody writes into it after it was published
    t_ns: int                         # the stamp Windows gave the picture
    minimap_box: Box | None           # where the minimap lies in bgr; None = the search did not find it


@dataclass(frozen=True)
class Overlay:
    box: Box                          # screen px
    first_seen_ns: int                # t_ns of the first picture that shows it; it is listed from the second one on, and a fade-in does not start it again
    kind: Literal["unknown", "death", "rune_panel", "known"]
    name: str                         # "known": the entry of the known-windows file; "unknown": "lie_detector" when its title was found, "whisper" for a whisper line (O20); else ""
```
`src/screen/windows.py` (U2a-1 adds `OverlayFinder` below it, B1a's U3 `NoWindows`):
```python
"""Windows that lie over the game: the seam between HudWatch and the window finder."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np

from src.screen.types import Box, Overlay


@dataclass(frozen=True)
class WindowLook:
    overlays: tuple[Overlay, ...]     # boxes in screen px, as HudState wants them
    title_active: bool | None
    death_window: bool                # True makes HudState.dead True


class WindowFinder(Protocol):
    """One per HudWatch; called on hud-watch only, except expect."""

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        """Once per picture, in order of t_ns; anchored = HudState.anchor_ok of this picture."""
        ...

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        """Any thread; box in screen px."""
        ...


@dataclass(frozen=True)
class GameCut:
    """The game picture with its title bar; nobody writes into bgr."""

    bgr: np.ndarray                   # a copy, at most 1366 x 799 (768 + title_h; fewer title rows when the window touches the top of the monitor)
    t_ns: int
    origin: tuple[int, int]           # screen px of bgr's top left; screen = origin + cut px
    game_y: int                       # row of bgr where the game picture begins (31, or fewer)
    minimap_box: Box | None           # in cut px
    anchored: bool
```
*Then `OverlayFinder(masks: Sequence[Box] = ())`*, masks in game px. It keeps the ring of 2.2 and does the look-up of the title with all its rules (2.7); it lists nothing else yet. `look` gives `title_active=None`, `death_window=False`; `expect` only stores the call. The PNG is cut from the screenshot in the main checkout as 2.7 says; it shows only the two words.
*`window_pictures.py`*, for U2a-2 and U2b too:
- the fixed cuts and the masks (*Pictures*, below), and a paste function (light, dark, copy; at once or fading in);
- the made world: a textured world larger than the picture, moved in whole px, a second layer at half speed, the HUD pasted fixed, with camera paths of three kinds: standing, walking, jumping (`des-b1r2/made.py` shows how);
- the Lie Detector's windows, cut from the two screenshots: the test = rows 122 to 719, columns 126 to 893 of the `in_progress` picture, pasted at (300, 84), its field (rows 31 to 526, columns 11 to 755 of the window) moved 3 px per picture; the warning = rows 389 to 784, columns 553 to 1001 of the `prep` picture, pasted at (896, 351). They exist only on the PC (part 3, trap 7), in the main checkout, so each test that uses them also runs on a made window of the same size that carries the committed PNG at (10, 8).

Tests: `test_lie_detector_title_while_scrolling_and_in_a_jump`; `test_lie_detector_title_at_every_odd_and_even_place`; `test_lie_detector_title_fading_in` (0.5 s and 1.0 s: a cause within 1.5 s); `test_title_missing_in_one_picture_keeps_its_age`; `test_two_pictures_without_the_title_end_it`; `test_missing_title_picture_raises_with_its_name`; `test_no_np_ints_in_overlay`.
*Done, U2a-1:* green; a local slow run over all 1,507 pictures of the two recordings finds the title in none and reports the highest value; both windows are found in every picture into which they are pasted at full strength, live and on JPEG 70; the time of the look-up is reported. ~60k.

**U2a-2: 2.2 to 2.5 and the three changes of 2.1.** U2a-2 leaves masked blocks out, U2b makes them weak (2.6) and fills them from the layout. `look` gives only the kind `unknown`. Start from the prototypes (`des-b1b/finder.py`, the dense core in `des-b1r/f3.py`, and `des-b1r2/f4.py` with `win=1`, whose 75 % is now 70 %: written from 2.3 to 2.5, with rule 2 and the exception of 2.3, rule 4; rule 3 of 2.4 from `des-b1r3/var2.py`, `var='old'`). Order: rule 2 of 2.4 is written and tested before the constants are touched, then changes (1), (2), (3), then the exception for a big window and `undecided`.
Tests: `test_window_opened_in_a_jump_is_found_at_next_scroll` (first); `test_window_listed_in_second_picture_with_first_pictures_time`; `test_guard_pair_after_a_hole`; `test_fade_half_and_one_second`; `test_low_contrast_fade`; `test_jump_after_a_fade_keeps_the_window`; `test_copy_of_the_same_picture` (200x150 and 400x300); `test_window_while_scrolling`; `test_jump_picture_is_not_remembered`; `test_memory_waits_after_a_poor_scroll`; `test_big_window_with_a_still_camera` (767x597 at (300, 84), light, dark, at once, 0.5 s, 1.0 s: found, and the memory under it is kept); `test_real_jump_is_not_a_window`; `test_region_of_rule_2_is_as_old_as_its_blocks`; `test_undecided_after_a_jump_and_without_a_memory`; `test_window_beside_a_moving_monster_is_found`; `test_moving_inside_still_frame`; `test_look_changes_age_stays`; `test_effect_that_ends_leaves_no_overlay`; `test_effect_ending_during_a_scroll`; `test_camera_stop_is_no_window`; `test_uncovered_fixed_sky_is_no_window`; `test_fixed_sky_known_for_long_is_no_window_after_a_poor_scroll`; `test_window_opened_just_before_a_poor_scroll_is_found`; `test_slow_fog`; `test_resting_monster`; `test_start_window_is_not_listed`; `test_same_answers_on_jpeg70`; `test_no_np_ints_in_overlay`.
*Pictures* (U2a-1 and U2a-2). Fixed cuts `[rows, columns]`: ff2 `[177:945, 360:1726]`, `wild_boar_land` `[228:996, 443:1809]`, the title rows left out (`game_y=0`), `anchored=True` except where another program lies over the game; JPEG 70 by `cv2.imencode` in the test; the masks of 2.6 as constants of the test.
Tuning: `wild_boar_land` 0 to 248 and 572 to 799, ff2 pictures 0 to 149, stream 11.36.55 (376 pictures). Held out: `wild_boar_land` 249 to 569 (played from 225 on, so that the memory is there when the window of 00249 opens) and 800 to 1177, ff2 150 to 306, streams 11.40.39 and `11.36.55 (1)`; 11.41.41 is the zoomed one and is not used. The held-out part runs once, after all constants are frozen and committed; a change after it needs new pictures. (Both parts were seen by B1b's and DES-B1R's prototypes, so the first recording at 5 per second, U5, is the real test.) A stretch never starts while a window is open. Not counted as false in `wild_boar_land`: the real windows 00249 to 00289, 00325 to 00327 (dimmed screen) and 00345, and 00565 to 00571 (the minimap changes its style there [I]).
*Done, U2a-2:* green; on the held-out part (hold = listed with an age of 0.4 s, cause = with 1.0 s):
(1) every solid window of 200x150 and 400x300, and 767x597 in the middle with a still inside, pasted into ff2 is listed, held and a cause within 1.5 s, live and on JPEG 70; the copy look only up to 400x300, because a larger copy of the same picture is read as a scroll and missed [M, DES-B1R2], and real windows are no copies; the same table for the two streams is reported with the cause of every miss and does not decide (compression, few pictures);
(2) no false window of 0.4 s or older in ff2 and none of 1.0 s or older in `wild_boar_land`; no title found in any picture (the prototype meets this only with rule 3 of 2.4 as written there: `des-b1r3/var2.py`, `var='old'`; without it 00409 is false);
(3) the real windows in `wild_boar_land` are listed by their third picture: equipment window 00249, inventory 00257 and see-through from 00265, rune panel 00268 and 00345;
(4) windows pasted into `wild_boar_land` while she moves: found of 25 random places, reported with the cause of every miss (2.1), does not decide at this pace;
(5) made pictures at 0.2 s with a scrolling world, by the three bars of 2.5: (a) the two Lie Detector windows always a cause within 1.5 s; (b) every window of 200x150, 400x300 and 767x597 that opens in a clear view (2.5) a cause within 1.5 s, at once and with fades of 0.5 s and 1.0 s, at least 20 of each, half of them where a pair of 16 px or more follows within 2 s after full strength; (c) of the others of 200x150 and 400x300, while she walks, at least 8 of 10 within 10 s; how many of the others of 767x597 are found is reported. Rule 5 of 2.4 (fading) was in no prototype of the figures in 2.5; their 6 misses of 126 are its first test (`des-b1r3/bars_move.pkl`, path `play`: starts 339, 1106, 2794, 3902: 200x150 dark, 1.0 s; 1106, 1108: 767x597 dark, 0.5 s). Run again with the 70 % of 2.3 the two of 767x597 are a cause in time. The four of 200x150 change by only 9 to 12 grey levels per picture, so 30 to 39 % of their blocks never get `came_new`, and the memory of the prototype follows the fade (`eqC&~cov` in `f4.py`; 2.4 has no such line, so take it out). With both put right as rule 5 now says, all four are a cause after 1.2 s, and the 1,178 pictures of `wild_boar_land` and the 307 of ff2 give no false window [M, DES-B1-F4, `six.py nocreep`, `false5.py`];
(6) `look` at most 60 ms in 95 % of the pictures, the search for the title included, and 12 ms median while the camera is still without that search, on the PC with nothing else running. When it is slower, the times are reported; the title is never looked for in fewer pictures. *Measured after U2b [M, B1b-U2b-2b and its review]:* met while the camera stands (27 ms median, 36 at 95 %, with the title); while it moves 36 median and 72 to 74 at 95 % (249 to 254 before U2b). The picture period is 200 ms, so it is accepted.
*If (1), (2), (3) or (5) fails:* `PARTIAL` with the pictures, not a changed number.
*Afterwards:* the same finder, unchanged, over the first 30 minutes of play at 5 pictures per second, false windows and pasted windows both: U5. ~105k.

**U2b: weak masks (2.6), `expect` and the kind `rune_panel` (2.8), not anchored (2.5), `title_active` from U1's `read_title`, `play`, `HudWatch`'s default changed from `NoWindows` to `OverlayFinder`.** `[own]` `HudWatch.windows` is the finder in use, so that B6a's unit 5b and U5 can ask `undecided`.
Tests: `test_window_over_each_mask_and_over_the_minimap`; `test_window_moved_state_goes_back`; `test_expect_in_area_and_too_late`; `test_replayed_expect_gives_the_same_kind` (stamps far from the present clock); `test_panel_first_seen_after_a_burst` (the hole follows the call at once; it begins 0.4 s after a call already taken up; it begins 0.8 s after it: `unknown`); `test_panel_listed_again_after_5_s_is_the_panel`; `test_window_opened_in_the_area_after_the_call_is_unknown`; `test_title_overlay_is_never_the_rune_panel` (the title inside the area of a running call); `test_title_is_found_while_not_anchored`; `test_missing_title_picture_refuses_the_start`; `test_play_lists_each_overlay_with_its_life`.
Done: green; U2a-2's points (1), (2), (3) and (5) still hold with the weak masks. ~70k.

**U3. Known windows.** Files: `known_windows.py`, `learn`, the first entry. The command reads folders of the recorder (`load_pictures`); the first entry comes from old PNG files, so it is made by calling `learn`'s function on the fixed cuts of `tests/screen/window_pictures.py`. Tests: `test_known_by_look_not_by_place`; `test_window_over_known_is_unknown_with_old_age`; `test_changed_text_still_matches`; `test_learn_refuses_*` (few pictures, no texture, matches a Lie Detector picture, matches another entry); `test_death_entry_sets_death_window`; `test_title_overlay_is_never_known`; `test_broken_file_names_entry`.
Done: green. (The planned bar, the curse notice `known` wherever it is listed, fell with its entries, H263.) ~70k.
*Built* (B1b-U3): entries for MULTIKILL (yellow, red), none for the curse (2.7), `learn` as a function and as a command (2.7, "As built"). No death window yet (M11).

**U4. `keep`, and M2, M3 on the first recording. Subtle: deletes data.** Files: `record.py`, `src/screen/CLAUDE.md`. Tests: `test_keep_copies_then_deletes`; `test_thinned_holds_sum_and_hours_of_the_input`; `test_clips_of_all_six_reasons_are_kept`; `test_crash_before_delete_loses_nothing` (exception in the read-back); `test_refuses_*`; `test_thinned_folder_loads`; `test_expects_stay`.
Then, with recordings of B1a's U5 (game open, no key):
- *M2, second part:* `play` prints the share of `title_active` True, False, None and each change; an agent looks at 20 pictures of each. The window is moved only when Hong happens to move it. Pass: no wrong state; `None` only where something covers the bar. The first part (test window, the pass) is B6b's.
- *M3:* B1a's readers over the recording; `record export` of 200 pictures spread over HP high, about 50 %, low, a drink, a level-up; an agent compares the numbers by eye (gate of phase 0: 200 right). What was not seen (HP under 20 %, a level-up) is written down, not staged.
- `play` over everything recorded; each overlay of 0.4 s or older is looked at and goes to a known entry, a mask, or a fault of the finder.
~80k.

**U5. The finder on real play at 5 pictures per second, and M13. Subtle: this decides whether runs may go on with nobody watching.** What it cannot show: "Gap" under *What it decides*. Nothing recorded so far can show 0 false alarms in 2.5 hours of play. No source file changes here: a fault that is found is a unit of its own. Hong is not needed for the recordings.

*Part A, she stands, no key: 65 minutes* with `python -m src.farm.measure.record_game --minutes 65 --label standing` (exactly 60 would give a little less than the 1.0 hour that `preflight` asks for, because of holes and the start), on a PC nobody uses, the game visible. Built first: B1a's U1 to U5 (the recorder), U2b, U3, B6a's 5a and 5b (the counting). This is the 1 hour of step 1 of §7. If she dies meanwhile, that is a `true_events` entry.

*Part B, she walks and fights: at least 90 minutes,* recorded by the farm command's own recorder. **The bot walks only through the farm command** `python -m src.farm.run`: H187 amends H169, so with nobody at the PC an agent never runs the plain walk (`src.route.walk`), the rune run or `measure_moves.py`, because they cannot stop at the first human input. All of H169 and §6 holds for every session: keys only through the board, the PC idle for 10 minutes before, the end at the first input, nothing that inspects windows or processes (H56).
Built and passed first: B2b's farm command with everything it needs, M4 (else `SCREEN_PERIOD_S` is `None` and the start is refused), B6b's proofs, and **step 1 of §7**: part A and the old recordings without a false alarm, and the covered-window test. (Flashing the board, M1 and M4 part b come before and need Hong's word that MapleStory is closed; the recordings do not.)
Sessions as step 2 of §7 says, each watched by an agent: five of 3 minutes, then of 10 minutes; with eight of those 95 minutes. The next start is possible 10 minutes after the last key, so this takes about 3.6 hours. Together with part A about 2.6 hours of pictures, 12 GB. If hours are missing at the end (true events, holes), more sessions of 10 minutes follow.
`summon_oni` is switched off in the profile until M13 below has passed.

*Counted:*
| Number | How | Must be |
|---|---|---|
| **false alarms** | B6a's `false_alarms --set <set.json> --class-key kanna --hours 2.5 --moving-hours 1.0`; every unknown overlay of 0.4 s or older is looked at first, real windows go into `true_events` | **0 in at least 2.5 hours, at least 1 hour of it moving** (§7) |
| **missed windows** | pasted at random times into pictures in which she moves, half of them within 1 s after a scroll of 16 px or more: (a) 40 Lie Detector windows (warning and test, real size and place, the test's field moving, as in U2a-1); (c) 100 solid ones of 200x150 and 400x300 at random places, at once and with fades of 0.5 s and 1.0 s, without those that open in a clear view (2.5); (b) 60 [F] of 200x150, 400x300 and 767x597 (inside still) in a clear view, from all pictures of parts A and B, standing included, with the same three ways of coming, at least 20 of them where a pair of 16 px or more follows within 2 s after full strength; and `covered_passed` | **(a) each a cause within 1.5 s; (b) each a cause within 1.5 s; (c) at least 8 of 10 [F] of those after which the camera moves (16 px or more in at least 3 of the next 10 pairs [F]) a cause within 10 s; `covered_passed` true.** When 1,000 random moments do not give the 60 clear ones: `PARTIAL` with the share of undecided pairs; no run without a watching agent |
| reported, does not decide | false windows of 0.4 to 1.0 s per hour (each holds her keys for a moment), share of undecided pairs (F2), the share of (c), how many of (c) within 1.5 s and the longest wait, how many of 50 windows of 767x597 outside a clear view within 10 s, see-through windows found, `look`'s times | - |

0 in 2.5 hours means, with 95 % confidence, fewer than 1.2 false alarms per hour (3 / T, §7); it does not mean never.
*First look after 30 moving minutes* (about seven sessions), with the finder exactly as U2b and U3 left it: both numbers over these pictures. It comes early so that a finder that cannot work is known before the other hours are recorded.

*What it decides.* Both numbers met **and the gap below closed, or accepted by Hong himself (ADJ294)**: the gate run of phase 1 (30 minutes that no agent has to watch) may be tried. The gap is closed when one picture from Hong's own client shows the Lie Detector's title with a score of at least 0.7, or his title has replaced the crop and the title rows have been judged again.
**Gap: a Lie Detector that looks different is not noticed.** **What these numbers do not cover, to be written into the report of U5 and the summary for Hong:** an unknown window about as big as the Lie Detector's test (767x597) that opens just after a camera jump is mostly not found (13 of 48 within 10 s while she walks, 0 of 18 while she stands [M, DES-B1-F3]) and has no bar. The only window known to be that big is the Lie Detector, which is found by its title. Worst case: its title looks different on Hong's client; then her keys can go on through the whole test, she fails it, is moved to another map, and the run ends there [I]. U5 also reports how many of 50 windows of 767x597 outside a clear view were found within 10 s; this does not decide.
Not met:
- **A false alarm.** It only stops keys, so the watched sessions may go on, but only after the end has been looked at and cleared (H186), the cause is repaired (known window, mask, rule) and everything recorded has run again; B6b's `preflight` refuses a session before that. Every longer run and every run without a watching agent stays refused until 0 in 2.5 hours is reached (`preflight --gate`). The recording it was found in stays as a test and gives no hours, so its time is recorded anew.
- **A missed window.** The dangerous direction: **no unattended key of any kind, watched sessions included,** until it is repaired and both numbers have run again. `preflight` refuses only when `covered_passed` is false; for a miss in (a) or (b) the agent of U5 stops the sessions and reports it. First remedy: for (a) the crop or the limit of 0.7 (2.7), for (b) the rule of 2.3 to 2.5 that lost the window. (c) under 8 of 10: `PARTIAL` to the orchestrator; watched sessions go on.
- **More than 3 false alarms [F] in the first 30 moving minutes, or the same fault again after its second repair:** stop, `PARTIAL`; the design of §4.6 comes back to the orchestrator (ruled when U2a was put first). Never a changed number.

*M13, Oni's icon against the dot finder, from the same recordings.* It fits: the recorder keeps the minimap without loss (B1a 2.8). It needs one more session after the five of 3 minutes and before any run in which Oni is out: B9's `python -m src.farm.measure.lasting --skills summon_oni --minutes 3` (M10; its unit T3), in which she casts Oni twice and stands still. It goes into the set as `idle`.
Counted with a script: every picture from 1 s to 50 s after each cast, about 500; `bgr[minimap_box]` turned to RGB → `CharacterLocator.from_files(assets/chr/chr.png, assets/chr/chr_mask.png).locate`. Her place = the median of the 5 s before the cast; when a monster knocks her away, the game picture decides where she is.
Passed: no position more than 2 px [F] from her place, and no failure for longer than 1.0 s [F] in a row. An agent looks at 10 crops and writes down whether Oni shows an icon and how it looks.
Not passed: `summon_oni` stays off in every run; the repair is a unit in `src/route/character.py`, tested on this recording. Tengu (level 60) is asked again when she has it.

Done: both numbers and M13 in the notes with the folders and the picture of every alarm and every miss; `set.json` complete. ~70k, spread over the sessions; hand over between part A, the first 30 minutes and the rest.

## Part 5. Open facts (none holds up another unit)

| Id | Fact | Settled by | Until then |
|---|---|---|---|
| F1 | **The main risk.** False windows per hour while she moves and fights at the real pace: the prototype gave 8 in 8 minutes of play at 1 picture per second, with the changes of 2.1 0 in 1,138 such pictures [R], which says little about the real pace; how much of a scrolling picture the shifts explain (80 % is a first value; at 1 s apart up to half stays unexplained [M]) | **U5**, then M15 | watched sessions of at most 10 minutes after step 1 of §7; no gate run |
| F2 | How often a pair is undecided, so that a window opened just then waits for the next camera movement | U5: windows pasted into real play | small windows that open in an undecided pair, or are still fading in when one comes, wait for the next movement of the camera: 60 of 66 within 10 s on walks, 6 of 26 while she stands [M, ADJ273]. Accepted (ADJ273): the Lie Detector is found by its title. Unknown windows of 767x597 that open like this: 13 of 48 and 0 of 18 [M, DES-B1-F3]; no other window of the game is known to be that big [I] |
| F3 | Maps with a sky that never moves while the ground does | first recording on such a map | rule 4 of 2.4 |
| F4 | The rune panel's drawn area after the patch, and how often it is listed (in the three usable streams never [M], on Hong's own client in several pictures [R]) | M8 | factors of 2.8 |
| F5 | **After the patch of 2026-12-22 look again at:** the title bar's height and caption, every mask, the chat box, the buff row, the curse notice, the panel | B1a's first recording | all numbers are from before |
| F6 | The death window (M11), whispers (M14) | as in the design | unknown window; not noticed |
| F7 | A window smaller than 200 x 150; or a still one so large that less than 15 % of the unmasked blocks stay free, while the minimap and the bars stay free too (1000x640: 6 of 36 found [M, DES-B1R2]). No such window of the game is known [I] | a recording of a real one | not found by design |
| F8 | Dark window colours in Windows | only if Hong uses them | title unreadable, no start |
| F9 | Oni's icon on the minimap (M13) | U5 | `summon_oni` off in the profile |
| F10 | **Whether a Lie Detector on Hong's client carries the title of the two screenshots, how it opens, whether its field moves (O18).** Nobody has recorded a real one | the first real one | the crop from the screenshots. When it looks different it is not noticed and the keys go on, also in a run that nobody watches: 2.7, "What is not proved"; U5, "Gap" |

## Proposed shared changes

- **W1 (§4.1 "Listed from the first change"; §4.11, comment at `Overlay.first_seen_ns`).** "It is listed from that picture on" becomes "it is listed from the second picture on that shows it, with `first_seen_ns` of the first". Reason: 2.5, rule 2. Every reader's age in the table of §4.1 works unchanged, and the sentence of §4.5 that one picture may be enough falls away: the guard keeps two. The comment of `Overlay` in part 4 already says it the new way.
- **W2 (§4.1, "The rune panel"; comment at `HudWatch.expect`).** The overlap of 0.5 and the 1.3 times area are replaced by the panel area of 2.8 and the 0.3 s after the call, with the exception for a hole that begins at most 0.6 s after it (rune burst). Reason: with the panel as drawn today neither number can be met. For B5a: `panel_seen` stays as it is; its 2.4 already says the same. For B6a: the test with a window inside the panel's area during a try expects `unknown` when it opens more than 0.3 s after the call and not during a burst.
- **W3 (B6a, budget command).** After its verdict it writes one `keep-<folder name>.json` per recording beside `result.json`: the object of 2.10 with the same six reasons, `sha256` and `hours` as judged, and no file for a recording whose run the needs-a-look file names. This replaces the bare list, and the limit of 40 clips for all reasons, in B6a 2.9, point 6. It counts the hours of a thinned recording only while the sum of the reader files is the one in `session.json`.
- **W4 (§4.1, first layout values; B1a 2.2).** `HudLayout` gets `masks` and the four title fields. Nobody outside DES-B1 reads them.
- **W5 (B6a 2.10).** The covered-window test gets one more look: see-through (60 % of the window, 40 % of the world). Until the finder passes it, its result is reported beside the verdict and does not decide it. Reason: 2.1; the rune panel is such a window and was missed in the streams. The real see-through windows of `wild_boar_land` decide in U2a-2. The same test now goes by the bars (a) and (b) of 2.5, asks `undecided` without the window, and has the Lie Detector's windows (B6a 2.10, done).
- **W6 (system design; ADJ273, T8).** §7, phase 0, after "In every case the keys end within 1.5 s after the first picture that shows a change (...)": "Exception (ADJ273): a window other than the Lie Detector that opens while the finder has no memory of the place (just after a camera jump or a badly explained scroll, or still fading in when one comes, H206) is found later: a small one usually within 10 s while she walks and not before the camera moves; one about as big as the Lie Detector's test mostly not at all." §4.1, after "It needs no template, ...": "The Lie Detector is also looked up by its title, which needs no memory (B1b 2.7)." §4.11, comment at `Overlay.name`: `"lie_detector"` for an unknown one whose title was found.
- **W7 (B1a 2.6, part 4).** `HudWatch` keeps its finder in the attribute `windows` (U2b makes it). Where B1a's part 4 says U2a it means U2a-1's first commit.
- **O4 is answered on pictures** (2.9): B6b may take the difference as given on this PC with today's window colours; M2 confirms it after the patch.
- **M13 (§6, B9 part 4).** It is measured in U5 with B9's `lasting` for `summon_oni`, before every other session in which Oni is out. So B9's order puts M6 of `summon_oni` and `order_spinning_strike` after it, and the profile starts with `summon_oni` off.
