# Before every run in the game

- Hong watches the run: he reads part 1, the agent part 2.
- Nobody is at the PC: the agent reads part 3. **Not allowed yet**, on any map: the start itself refuses it (H261).
- What has to be done once before the first run of part 3: part 4.

## 1. For Hong: a run you watch

Before you start:
1. Put your character on the farm map, on a platform, not on a rope.
2. HP and MP are full, the pet is out, and there are potions on their keys.
3. The game is on the second monitor. Helix looks only at that one.
4. The minimap is open, and you can see all of it.
5. Close the inventory and the big map. Nothing lies over the game. The usual chat lines may stay, but the chat is not open for typing (no cursor blinks in it).
6. No other player is on the map.

Start:

7. Open PowerShell with "Run as administrator".
8. Put its window beside the game or on the other monitor, not over the game. Don't minimise it later.
9. Paste the line the agent gave you.
10. Answer each of the five questions: type `y` or `n`, then press Enter. After an `n` or a line with `NO`, the run doesn't start. The line says what to do. If you can't do it yourself, show the line to the agent.
11. When it says "Focus the game window", click the **title bar** of the game within 5 seconds. Don't click into the picture: that can open a window.
12. Take your hands off the mouse and keyboard.

While it runs:

13. Keep watching until it ends.
14. To stop it, press **F12** or move the mouse. Helix then lets go of all keys.
15. **Press F12 at once when a window opens that you don't know, above all a bot test (Lie Detector).** Helix knows the bot test only from two pictures of other players. If yours looks different, Helix may not notice it and goes on pressing keys.
16. Press F12 too when somebody talks to you, or when something looks wrong.

After it:

17. It stops by itself when the time is up. Tell the agent what looked odd.
18. If it says "Something Helix does not know lay over the game" and no window was there, nothing is broken. The agent looks at the pictures, and you start again.
19. If it didn't start because you clicked too late, tell the agent, then paste the line again.

## 2. For the agent: a run that Hong watches

Before:
1. Hong has said in this session that he will watch this run. Never use `--watched` without that.
2. Use a checkout nobody works in or merges into. The board has the firmware that belongs to it.
3. The map's CSV and the profile are the right ones, and so is the farm file, if the map has one. Without one she attacks once after every teleport (H260); never make one just for this list, it switches that off. Ask Hong whether his keys have changed.
4. Play the same files in the simulator: `python -m src.farm.sim.run --map <csv> --profile <file> --minutes 10`. Every check says PASS.
5. `python -m src.farm.needs_look show` says there is no note. If there is one, go on at step 10.
6. At least 2 GB of memory are free with the game open. In PowerShell: `(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory/1MB`
7. Nothing else is running: no test, no simulator, no other agent's command.
8. Give Hong this as **one line**, with full paths and the same minutes twice. Start with 2 or 3 minutes, then go longer:

   `cd <checkout>; & <python.exe> -m src.farm.measure.preflight --watched --minutes <M>; if ($LASTEXITCODE -eq 0) { & <python.exe> -m src.farm.run --map <csv> --profile <file> --watched --minutes <M> }`

   Never answer the five questions for him. If he starts from the app, he runs the first half of the line before he presses Start.

After every end:

9. `python -m src.farm.measure.report <run folder>`. The folder lies in `data/farm/runs` of the main folder. Ask Hong what looked odd.
10. A note blocks the next start (`needs_look show`): look at its picture and at the last 10 seconds, then clear it by the rules that command prints. Never delete or edit the file. While the note is there, start nothing else that presses keys in the game either, no walk and no rune run.
11. Change one thing at a time, then play step 4 again before the next run.
12. Stop for the day when the character died, keys stayed down, a bot test or a player who speaks came, or the same fault came twice after a change.

## 3. For the agent: a run with nobody at the PC

Every line is done, or the run doesn't start. As long as Helix knows the bot test only from pictures of other players, the farm command refuses every such start, and `preflight` says so (H261: `BOT_TEST_SEEN` in `src/farm/start.py`).

**A. Once per sitting**
1. Hong has said in this session what he allows.
2. Write down whether this is a gate run, how long it is (the first ever: 3 minutes) and what is measured.
3. All five proofs of part 4 have passed. A change of the code can take one away; `preflight` names it with its command. After new firmware or a new pairing, delete `m1.json`, `m2.json` and `link_loss.json` in `data/farm` of the main folder and do part 4 again.
4. The false-alarm budget has run since the last change of the readers or rules (`src/screen`, `assets/hud`, `src/farm/safety.py`, `src/farm/run_end.py`). Its `set.json` lies in `data/farm/budget` of the main folder:
   `python -m src.farm.measure.false_alarms --set <set.json> --class-key kanna --hours 1.0 --moving-hours 0`
   Before a gate run of L hours: `--hours` 5 x L (at least 1.0), `--moving-hours` 2 x L.

**B. In the 5 minutes before the start**

5. `python -m src.farm.measure.preflight --minutes <M> --look <scratch folder>/<new name>.png`, with `--gate` before a gate run. All points say ok. "NO" on the idle time: wait. "NO" on administrator: only Hong can change that, so stop.
6. Look at the picture. The game lies open on the second monitor, nothing over it. The character is alive, on the farm map, on a platform. The pet is out.
7. No lock screen, no administrator prompt, no message box, no remote window over the whole screen, no question waiting in a terminal.
8. At most 8 windows are open. Count them on the taskbar in the picture, minimised ones too. Never let a program list them (H56).
9. No dot of another player. After an end with `other_player`: two such looks, at least 5 minutes apart.
10. Delete the picture: `python -m src.farm.measure.preflight --forget <file>`.

**C. Start**

11. From an administrator terminal, in the background, never with the app's Start: `python -m src.farm.run --map <csv> --profile <file> --minutes <M> --looked-at <the number after looked_at=>`

**D. While it runs**

12. Start nothing that opens a window, not even for a moment. No remote control. Nobody touches the PC: any input ends the run.
13. Look at the newest recorded picture about every 15 seconds. Something is wrong: make the empty file `data/farm/stop_now` in the main folder. Never Ctrl+C, never kill the program.

**E. After every end**

14. Read `stop.json`, `farm_summary.json` and `python -m src.farm.needs_look show`.
15. There is a note: look at the last 10 seconds and at a new picture (step 5; it is saved also when points say NO). If anything lay over the game, a second agent looks too and gets only the pictures and the rule. **Only Hong clears it** after a bot test, a question, a message from a person, the login screen, no picture, or two different answers.
    Else: `python -m src.farm.needs_look clear --cause "<what>" [--second "<what the second agent saw>"]`
16. After an unknown window or a death, no new start before step 15 is done and the cause is mended or written down.
17. Write down what was seen, also when all was well. Keep the pictures for the budget.
18. The next run starts again at B, 10 minutes after the last key.

## 4. Once, before the first run with nobody at the PC

These tests are the five proofs. The agent runs them; details in section 2.7 of `docs/superpowers/specs/2026-12-22-full-bot-b6b-focus.md`.

**For Hong, with the game closed (about 1 minute of your time):**
1. Close MapleStory and the programs you don't need. Write "MapleStory is closed".
2. Leave the PC on and unlocked. Come when the agent calls you.
3. Click the large test window once.
4. Each time it says NOW, do what it asks: move the mouse, press a letter, press a volume key, press F12.
5. It says "Finished, thank you". Then leave the PC alone for about 50 minutes: no mouse, no key.

**For Hong, with the game open (about 3 minutes):**

6. The game is on the second monitor, and you can see all of it.
7. Click a terminal on the first monitor. Then touch nothing for 1 minute while the agent records.
8. Click into the game and walk left and right for 1 minute while the agent records.

**For the agent:**

9. Steps 1 to 5: `focus_check link-loss` first, then the probe `link_loss_hold`, then `focus_check windows`, `windows --person` (Hong's step 3) and `pass`.
10. Steps 7 and 8: `python -m src.farm.measure.record_game --minutes 1 --label title-inactive`, then the same with `title-active`. Then `python -m src.farm.measure.focus_check title --active <recording of step 8> --inactive <recording of step 7>`.
    `--active` must be a recording in which the character walks by keys. One in which it stands proves nothing.
