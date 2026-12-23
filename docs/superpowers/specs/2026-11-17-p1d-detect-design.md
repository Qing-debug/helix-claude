# Phase 1 · Feature D: notice another player on the map

*Design, 2026-11-17. Part of Phase 1 in `docs/vision.md`; read that first. **Replaces**
`docs/superpowers/specs/2026-10-21-p1d-watching-and-logging-design.md` (watching and logging), which stays in git as
history; its goals are parked, not cancelled (H109). Plan: `docs/superpowers/plans/2026-11-17-p1d-detect.md`.*

## Why

Hong, chat 2026-11-16 (H109), verbatim: "honestly for now, feature D only really only nneeds onne thing, registerr
wheen someone else has joined the current map so that we can swap to a new channel (same map just different channel).
Everything else eis unnnecessary work for now".

This feature builds the first half: Helix notices that another player is on the current map. The channel change that
will use it is later work (Hong's pd192-4, below); nothing in this feature presses a key. Since Hong's answer of
2026-12-14 (H164, below) a detection also ends the walk.

## Goals

1. While a walk runs, Helix watches the minimap picture it already captures for the dot of another player.
2. A dot that stays on the minimap for 2 seconds counts as "someone joined".
3. A player who is already on the map when the walk starts counts the same as one who arrives later.
4. On a detection Helix shows it in the Route tab (and on the walk CLI's console) and ends the walk, so that no more
   keys are sent (H164; until 2026-12-14 the goal was to show it and walk on).

## Non-goals

- Changing channel, or any key press. Phase 3 in `docs/vision.md` keeps "changing channel (other players present,
  ...)"; Hong's goal above makes it the next step after this feature, not part of it.
- Everything else in the replaced spec: the lie detector, whispers, the white room, incident folders, full-screen
  pictures, the rolling screen trail, rune logging (parked, H109). The old plan's screen recorder (T2) and Reddit
  download (T3) stay parked on branch `p1d-watching`; nobody runs them.
- Watching while no walk runs (the Route tab idle, the map editor). Goal 4 ties the detection to a walk.
- Players the minimap does not show (a hidden GM, a hidden mode). Not detectable from the minimap.

## Decided by Hong

All verbatim from his Q&A page, set pd192 (2026-11-17; ledger `helix-share/.superpowers/sdd/2026-11-15-share/
progress.md:95-99`; question bank QB330-QB334), recorded in H109 and H110.

- pd192-1, how other players show (QB330): "Look at my two most recennt screennshots. The onee with orange dota
  denotes party members in the same map, the one with red dots denotes a stranger in the same minimap (not party nor a
  friend). I am not sure if someone you are friends with (game has each othe as friends thru the in gamee add friend
  mechanic) will be of a diffeerent colour so keep that as something we nneed to check".
- pd192-2, how long a dot counts (QB331): "2 seconds".
- pd192-3, a player already there at Start (QB332): "Count it, the same as a new arrival" (option A).
- pd192-4, what Helix does on a detection (QB333): "Show it in the Route tab and keep walking" (option A).
  **Replaced** on 2026-12-14 by Hong's answer to orch242-1 (H164), verbatim: "Later on, we'll implement the
  functionality that lets us swap channels for now, do A." A = end the walk when another player is seen, and send no
  more keys.
- pd192-5, merge rule (QB334): "Change your rule for Feature D only: build it off the route-walking branch, merge after
  review and your in-game sign-off" (option A). H4 is amended for D only (H110).

- need199-2, which dots count (PD194-D1), 2026-11-17 (H124), Hong's page answer verbatim: "we should have this as an
  option, the user can toggle wheether they wannt to hide from red dots or party members too but the default is to
  avoid anyone". So strangers (red dots) always count, party members (orange dots) count too by default, and the
  Route tab has a checkbox that turns party members off for a run ("What Hong sees"). The choice is not remembered
  between app starts, like Laps, and the walk CLI has no flag: it always counts party members. The orange diamond icon
  beside the own dot (Colours measured, "The own dot and the orange diamond") matters on every solo walk: without
  the finder dropping it, "joined" would fire 2 s after every Start.

## Open items

- **The friend dot colour is unknown** (pd192-1). A check for Hong's hands: with his second account (or a friend) added
  as an in-game friend and not in his party, on his map, an agent captures the minimap (capture only, no key). Until
  then the colour table has no "friend" row; a friend whose dot is red counts as a stranger.
- **The guild-member dot colour is unknown** (Hong has not mentioned guild members). Same visit, only if he has a guild
  member available (in his guild, not in his party, not a friend): the same capture and measurement. Until then there
  is no "guild" row; a guild member whose dot is red counts as a stranger.
- **What the Route tab shows, and the run-folder record (PD194-D2, PD194-D3, made provisionally).** Sections
  "What Hong sees" and "What is recorded" below are the provisional choices.

## Constraints and facts

- Anti-cheat (H56, standing fact): detection reads only `SharedInfo.minimap_frame`, the RGB picture the vision thread
  already grabs from the monitor (monitor capture is accepted, H58), under `minimap_frame_lock`, as
  `src/route/position.py` does. Nothing reads MapleStory's memory or opens, queries or enumerates its process or window.
  `tests/test_anti_cheat_names.py` scans `src/` and stays green.
- No key is sent by this feature: `src/watch/` imports nothing from `src.input`, `src.route`, `src.gui` or `src.vision`
  (an import-linter contract). So spec A's timing targets (Delivered timing, Timing realism) are untouched.
- "The current map" needs no extra work: the minimap shows only the map the character is on, so any other player's dot
  on it is on this map and this channel.
- Any map (Hong's standing fact): no per-map values; the colours and dot sizes are the game's, measured once.
- The walker and planner files stay frozen (`src/route/CLAUDE.md`, Traps); the watcher talks to the run only through
  `RunSession`.

### Dot colours measured from Hong's screenshots (2026-11-17)

Files (his two newest, the ones pd192-1 points to): `C:/Users/Qing_programming/Pictures/Screenshots/Screenshot
2026-11-17 000312.png` (298x283, Black Heaven Frenzied Ship: his yellow dot, 3 orange party dots, a green NPC) and
`Screenshot 2026-11-17 000326.png` (427x177, Lake of Oblivion / Nameless Town: his yellow dot, red dots, green NPCs,
portals). Method: the repo venv's OpenCV, `cv2.cvtColor(BGR2HSV)` (H 0-179, S and V 0-255); 8-connected blobs of the
pixels with S > 120 and V > 140; per blob the mean RGB and the H, S, V ranges; then each candidate range below run on
both files. The crops were also viewed enlarged (x4, x5): every player dot is a round colour core with a light grey
ring 1-2 px wide; NPCs are green capsules.

| Dot | File | Blobs | Mean RGB | H (median) | S | V | Core size (px) |
|---|---|---|---|---|---|---|---|
| Own (yellow) | 000326 | 1 | (226, 206, 48) | 25-30 (27) | 181-220 | 142-255 | 8x9, 59 |
| Own (yellow) | 000312 | 1 | (221, 207, 73) | 26-29 (27) | 124-198 | 145-251 | 12x12, 122 |
| Party (orange) | 000312 | 3 (two overlap on screen, still 3 blobs) | (202-214, 142-151, 38-51) | 16-25 (18-19) | 121-255 | 141-255 | 10-12 x 10-11, 76-94 |
| Stranger (red), whole dot | 000326 | 3 | (218-220, 6, 6) | 0 | 200-255 | 141-253 | 6-7 x 8, 40-42 |
| Stranger (red), partly hidden | 000326 | 3 | (214-225, 38-44, 38-44) | 0 | 127-255 | 142-255 | 4-5 x 7-8, 26-37 |

Things on the minimap that must not count: NPC capsules H 60 (6x10); portals H 95-102 (11x11 rings); triangles H 150
(magenta), H 85-86 (cyan), H 32-37 (yellow-green); in Black Heaven the map art, pink H 170-172 (S 121-198, V 141-220)
and red-brown H 6-13 (S 122-237, V 141-178); the orange diamond icon near the own dot (see "The own dot and the orange diamond" below).

Starting ranges, tested on both files: stranger H 0-6 or 174-179, S >= 150, V >= 180 gives the 6 red blobs of 000326
(4x5 to 7x6, 13-33 px) and nothing in 000312; party H 13-23, S >= 150, V >= 180 gives the 3 orange dots of 000312
(9x9, 9x8, 9x9; 49-67 px) plus two wide blobs in the "MINI MAP" title text (14x5, 11x5) and, in 000326, two thin blobs
on a quest NPC icon (3x4, 9x2), all of which a shape bound (each side 4 to 12 px, longer side at most twice the
shorter) drops (at S > 120, V > 140 the title blobs are 17x6 and 16x7, still dropped by the 12 px side).
Caveats: 000312 looks resampled (soft edges, dots about 1.4 times the size of 000326's), so neither
file fixes the dot size; the stranger range's margin to the red-brown map art is thin (V 178 against 180). The final
constants come from Helix's own captured frames (plan Task 1) and the scorer (plan Task 3).

The own dot and the orange diamond (Helix's frames, PD196-ADJ, re-run for PD196-PF and PD197-PF3; the diamond named in
PD197-RR RR2R-I1). On Fossil Foundry 2 the minimap shows, besides the own yellow dot (a yellow circle with a grey ring,
a solid 6x6 core of 32 px in Helix's frames), an orange diamond icon about 10 px across, described here by how it looks
(what it is in the game is not known and not needed). From outside in: a 1 px black outline; a 1 px yellow rim of RGB
(255, 238, 0), H 28, S 255, V 255, 20 px, a 10x10 blob in the own dot's yellow range; then the core, a diamond of 40 px
(an 8x8 box) in the party range, H 20-23, S 221-255, V 204-255 (a 1 px border of (204, 136, 0), the inside
(255, 204, 34)). It changes position during the run, and the own dot is sometimes drawn over part of it. The party
range therefore finds it: with the starting party range and one dot's bounds a party blob appears in 1,821 of the 2,044
frames of run `2026-11-12T152109Z` (and in 1 of the 65 of `2026-11-12T130308Z`), the whole core, 8x8, or the 4x8 part
the own dot leaves, mean RGB (230, 172, 24), for example in `frame_000400.png` (the whole icon is in `frame_000180.png`);
both runs are on Fossil Foundry 2 with nobody else on the map, so such a blob is not another player. The stranger range
finds none in the 2,109 frames. The finder must drop it (plan Task 2, "Own marker"; Task 3 scores the negatives for a
dot of any class). Only a blob of the own dot's size may do the dropping, and the diamond's own rim is one: of the 1,822
frames with a party blob (one each), the rim alone is within 2 px of it in 644 (the own dot is not), the rim and the own
dot both in 867, the own dot alone in 311 (it covers the rim). So the lower bounds of the size bound have a ceiling: at
most 20 px of area (the rim; at 21 a party blob comes back in 644 frames) and at most 6 px on the short side (the own
dot; at 7, in 317 frames), at the starting and the loose party thresholds alike. A party dot's own shaded lower rim has
pixels in the own yellow's H range (000312, the party dot at bbox (53,240): a 2x1 blob at H 24-25, touching the dot,
while the own dot is 37 px away), and title text and map art give many small blobs in that range, some of them
own-dot-sized (000326's title letters are 6-9x5 px, 16-19 px of area; harmless in a walk, because Helix's frames are
162x82 map-only crops with no title bar), so an unbounded rule drops a real party dot (PD196-RR RR2-I1). With a size
bound of 4 px on the short side and 12 px of area (the one-dot minimums) all 3 party dots of 000312 are kept and the
1,822 of the 2,109 negative frames that have a party blob have none left. The bound has no upper size limit, so a large
patch of yellow map art on another map would also count as own-dot-sized and drop a party blob within 2 px of it (a
missed party dot, never a false one). That is unmeasured: the largest yellow-range blob in Helix's 2,109 frames is the
own dot's 32 px, and in Hong's two screenshots the own dots (59 and 122 px); no map with a bigger yellow patch has been
seen.

## Design

**The dot finder** (`src/watch/dots.py`, pure numpy/cv2). For one RGB minimap frame: convert to HSV, mask each colour
class of a table (`DOT_CLASSES`: name, HSV ranges; rows "stranger" and "party" now, "friend" when measured), take
8-connected blobs, keep the ones inside the shape bounds, and return them as dots (class, centre, size). The shape
bounds are one dot's: each side 4 to 12 px, longer side at most twice the shorter, a minimum area. Title text, icon
slivers and large patches stay out. Two players close together are still found: the game draws the top dot whole, with
its outline and ring, over the lower one (Hong's party screenshot, 000312: the two overlapping dots stay two blobs, 9x9
and 9x8; 11x10 and 12x10 at S > 120, V > 140), so the top dot passes, and a count of players is a lower bound because a
clipped lower dot may drop. This is PD195-PF-D1, decided B as Hong (orch 196, PD196-ADJ): the provisional merged-blob
rule (a blob 13 to 26 px long counting as present) is dropped; if Helix's own frames (plan Task 1 Step 5) show one
dot-coloured blob wider than 12 px made of two dots, that is raised and a rule is sized from that blob. The own dot is
yellow, its own colour, and is never counted, and neither is the orange diamond icon beside it, whose core falls in the
party range ("The own dot and the orange diamond", above): the finder drops a party blob that touches or lies within
2 px of a blob of the own dot's yellow that is the size of the own dot (at least 4 px on the short side and 12 px of
area, and no higher minimums than 6 px and 20 px, the size of the own dot's core and of the diamond's rim; a smaller
yellow-range blob, such as a party dot's shaded rim, does not count) (starting rule; plan Task 2 "Own marker" and
Task 3 Step 6 settle it on the frames). A table row is the only change
needed to add a colour.

**Counting.** A frame "has a player" when it has at least one dot of a counted class. Strangers always count; party
members count unless the user turned them off (H124, PD194-D1): `dots.COUNTED` holds `stranger` and `party`, and
`dots.counted_classes(count_party)` is `COUNTED`, or `COUNTED` without `party` when `count_party` is False; the
`Watcher` takes `count_party` (default True). "Joined" fires once while anyone is present, so a stranger who arrives
while a party member is already counted gives no second message.

**The 2-second rule (pd192-2) and Start (pd192-3).** A presence tracker (`src/watch/presence.py`, pure, fake clock in
tests) is fed every new frame. "Joined" fires once when frames have had a player for 2.0 s, with no stretch of frames
without him longer than 0.5 s (a dot passing behind an NPC icon or under the own dot for a moment does not restart the
count; agent's value). "Left" fires when 2.0 s of new frames have had no player (agent's value, the same 2 s). After
"left", the next 2 s of presence is a new "joined". The tracker starts when the walk starts, so a player already there
is "joined" 2 s after Start, like any arrival. A frame that is not new (same object as the last one) is not fed. A
pause of up to 1.5 s with no new frame is the capture's own (the search every 22 s, a rune burst): with the dot on
both sides the player was there all along, and the pause is not counted as time without a dot. A longer one (the
minimap lost, a map change) ends a stretch of presence before "joined". Any pause of more than 0.5 s ends a stretch of
absence before "left": with no new frame from 6.0 s to 9.0 s, "left" needs 2.0 s of absence frames counted from 9.0 s
(H219).

**The watcher** (`src/watch/watcher.py`). A daemon thread `watch`, started by `RunSession` beside the recorder thread
when the walk starts and closed in its cleanup. It polls the shared frame 10 times a second (as the recorder does,
`RECORD_FPS`), copies nothing under the lock (it takes the reference, as `record_minimap.shared_frames` does), runs
the finder and the tracker outside the lock, and on "joined" or "left" calls the callbacks `RunSession` gave it. It
never stops the run itself and never presses a key: `RunSession` does the stopping, on its report (H164). A finder
that raises is reported once and the watcher stops watching; the walk goes on. The simulator and
`tools/route_tab_sim.py` pass no watcher.

## What Hong sees (PD194-D2, made provisionally)

- On "joined": the Route tab's status line gets " Another player is on this map (since HH:MM:SS)." after its running
  text ("Running. F12 or Stop ends the run. Clicking this app also stops it.", `route_tab.py:296`), and the console box
  gets "Another player is on this map: 1 stranger, seen for 2 s (HH:MM:SS)." (counts per class, a lower bound: a dot
  drawn over another can hide it). HH:MM:SS is local time, as the Saved runs list shows it (`_localStart`, `route_tab.py:234-242`),
  of the moment "joined" fires, 2 s after the dot's first frame (the same time in both lines).
- On "left": the players text leaves the status line and the console box gets "The other player has left the map
  (HH:MM:SS)."
- The status line keeps the run's warnings (a recording stopped, the watcher not watching) after the players text, in
  the order they arrived: running text, then the players text, then the warnings. A players change never erases a
  warning, and a warning posted before the run's `running` event is kept.
- The Route tab's settings (Laps, Minutes, Countdown) have a fourth, a checkbox "Also count party members as other
  players" (H124), ticked by default, greyed out during a run like the others, copied into the run's `session.json`
  as `count_party`. Unticked, only strangers count. It is not remembered when the app is closed. The console line
  counts per class, so with party counted it can read "1 party, 1 stranger".
- The walk CLI prints the same console lines. No window, sound, dialog or focus change (spec
  `2026-10-31-route-tab-design.md` 5.12).
- A detection ends the walk (H164). After the "joined" line the console box (and the walk CLI's terminal) says "So the
  walk stops here. No more keys are sent.", and at the end "stopped: other_player (other_player)". `stop.json` reads
  reason `other_player`, the exit code is 15, and the Route tab's status line says "Ended: Helix saw another player on
  this map at 14:03:07, so the walk stopped. No more keys were sent. Details: the console box on the Setup tab."
  (without " at 14:03:07" if the time cannot be read).
- If the watcher cannot watch (it fails to start, or the finder raises): one console line and the same words as a
  warning on the Route tab's status line, as a recording failure shows, "Not watching for other players: <reason>. The
  walk goes on, but it will not stop if another player comes." Without the warning the status line would read plain
  "Running" for the whole run, which looks like "nobody came". If only the report of a detection fails (the watcher
  still watches), the warning says so instead: "Could not report another player: <reason>. The walk stops all the
  same." On the walk CLI the printed line is the report.

## What is recorded (PD194-D3, made provisionally)

Each run folder gains `players.jsonl`: one line per "joined" or "left", `{"event", "t_ns", "wall_utc", "dots": [{"class",
"x", "y"}]}`, written as it happens. It is the sign-off's evidence and what the later channel change will read. The
minimap recording (H62, `frames/`) already shows the dots themselves.

## Verification

- Positives: Helix's own captured minimap frames with strangers (a town) and with party members (Hong's party), plus
  his two screenshots; negatives: the minimap frames of past runs (`data/route/*/frames/`; 2,109 frames at
  2026-11-17, all on Fossil Foundry 2), checked to have no other player. `data/recordings/ff2_2026-10-21` is not used: it
  is 307 full-screen 1920x1080 captures, not minimap frames.
- The scorer (`src/watch/harness/eval_dots.py`) prints, per class, positives hit and false dots on negatives.
- Unit tests for the finder (synthetic dots in the measured colours, with ring), the tracker (fake clock), the watcher
  (fake frames) and the session and tab wiring (the fakes of `tests/route/test_session.py`).

## Reliability targets

*Set by Claude; Hong can override any of them.*

| What | Target |
|---|---|
| Finder, positives | Every positive frame gives at least one dot of its class (not counting the orange diamond beside the own dot). |
| Finder, negatives | 0 counted dots on every negative frame, and 0 dots of any class (the orange diamond beside the own dot included): the 2,109 frames that exist (2026-11-17), all Fossil Foundry 2, well under the 5,000 first aimed for; one map's negatives cannot show another map's red art, so other maps are covered only by the in-game sign-off and later runs (the scorer prints the number). |
| Cost | One finder call on the minimap frame Helix captures (162x82 on Fossil Foundry 2, the only map with a map file; real frames, with the own dot and the orange diamond) under 2 ms at p99 on the dev PC, so 10 calls a second take under 2% of one core (the capture loop takes about 12.5%, H80). Measured 2026-11-17 (PD198-ADJ): p99 0.4 to 0.75 ms with the PC near idle, 1.7 ms with other work running. A bigger minimap costs more CPU but not detection time (one call stays far under the watcher's 100 ms period) and the finder takes any size: on the largest real minimaps seen (Hong's screenshots, 427x177 and 298x283 with the panel frame; web captures up to 437x210 and 400x263) p99 was 1.7 to 5.5 ms, and on an 800x500 test frame, far larger than any minimap seen, 7 to 14 ms (15.8 ms with `tools/check.py` running). Time it again when a map whose minimap is larger than about 440x290 gets a map file. |
| In-game sign-off (supervised, Hong) | A stranger (or Hong's second account, not in his party) entering the map stops the character within 2 to 3 s, and the status line says why; one already there at Start ends the walk about 2 s after it starts; 0 detections over his solo supervised walks. |

## Shipping

Only code that really works is merged (Hong, 2026-10-21). Under H110 (pd192-5, amending H4 for D only): branch
`p1d-detect` off `p1b-route-walking`; it merges after review and Hong's in-game sign-off, without waiting for Feature C.
