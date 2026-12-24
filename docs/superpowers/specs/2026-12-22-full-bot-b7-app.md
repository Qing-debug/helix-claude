# DES-B7: the app (one main tab, farm start and stop, live status, later the editors)

Design = `docs/superpowers/specs/2026-12-22-full-bot-system-design.md` on p2-design at 3c6aa6b. Code read on p2-bot at f29d236, for fix round 1 at 3be639d. Mock-ups: `b7-mock/*.html` (list in 2.12).

## 1. Scope, inputs, what it gives and takes

Phase 1 (units A1 to A5): the merged tab (H155), the message list (H161, H196), class, profile and map rows, start and stop of a farm run, live numbers, the needs-a-look panel, one plain sentence for every end (H151, H196).
Phase 2 (units E1, E2): profile editor, farm-point editor. Same tab, two more buttons.
Not here: the class picker's source and the text of `no_way` (B10 unit c1), `make_farm_session` (B2b), all rules about ends (B6).

### 1.1 Files
| File | State | Holds |
|---|---|---|
| `src/gui/gui.py` | changed | window, zoom, scroll, map loading, minimap canvas; no Notebook any more |
| `src/gui/setup_rows.py` | new | the rows across the top (class, profile, map, run kind, limits). The only file of the tab with a `ttk.Combobox` |
| `src/gui/messages.py` | new | `MessageLog` (pure) and `MessageList` (widget) |
| `src/gui/run_texts.py` | new | every sentence about a start or an end: the "hands off" texts of 2.4, `endedText`, `stopText`, `happenedText`, `lookText`, `farmSentence`, `detailText`, all tables. Pure, no Tk |
| `src/gui/farm_panel.py` | new | `FarmNumbers` (row of live numbers), `NeedsLookPanel` |
| `src/gui/profiles.py` | new | `list_profiles`, pure |
| `src/gui/route_tab.py` | changed | run control only: state machine, worker, drain, focus rule, live view, saved runs |
| `src/gui/profile_editor.py`, `src/gui/farm_editor.py` | new, P2 | the editors |
New files are snake_case inside; `gui.py` and `route_tab.py` stay camelCase (root `CLAUDE.md`, Naming).

### 1.2 Takes
| Name | From | Thread | Used for |
|---|---|---|---|
| `make_farm_session`, `FarmSettings`, `FarmStatus`, `Mode` | `src.farm.session` (B2b; re-exports) | called on Tk; the session runs on `route-run` | start, numbers |
| `RunEvent` kinds `farm` (at most every 0.5 s and one after `ready()`, `data: FarmStatus`), `rune` (one line when a rune is new on the map and one per finished visit) | `src.route.session` | posted on `route-run`, drained on Tk | numbers, message list |
| `read_needs_look() -> NeedsLook \| None`, `clear_after_person_looked() -> Result[None, str]` | `src.farm.needs_look` (B6a) | Tk | panel |
| `Profile`, `load_profile`, `save_profile`, `new_profile`, `KEY_NAMES` | `src.profile` (B3) | Tk | picker, editor |
| `farm_path_for(map_csv, class_key)`, `csv_sha256`, `load_farm_file`, `read_farm_file` (for a file whose map was saved again, which `load_farm_file` refuses), `save_farm_file`, `validate_farm`, `farm_notes`, `default_plan`, `restamp` | `src.farm.plan` (B8) | Tk | "Farm file" line, editor |
| `score_plan`, `PlanScore` | `src.farm.plan_score` (B8) | Tk | the editor's line of expected monsters per hour (E2) |
| `CLASS_TABLE`, `class_data_of`, `ClassData.game_settings`, `.kit`, `moves_for` | `src.classes` (B10, B3) | Tk | picker, editor |
| `shared.minimap_lines` (`queue.SimpleQueue[str]`) | `src/main.py`, put by the capture thread | drained on Tk | message list only |
Clock: `RouteTab`'s `clock` (`time.monotonic`) for the close wait; message times are local wall time (`datetime.now()`).

### 1.3 Gives
Nothing to other units except the texts: `src/gui/run_texts.py` holds what-to-do advice for each `StopCause` (B6 words only what happened). A new cause without an entry still shows its `detail` (2.7), so B6 never waits for this file. `RouteTab` gets the keyword `state_dir` (2.5) for tests and the simulator tool.

## 2. The design

### 2.1 The window
One `tk.Frame` in the window, no Notebook. Default size stays 1120x1000. Order from top to bottom, with the picture area the only one that expands. Pack order: areas 1 to 7 at the top, then area 9 with `side=BOTTOM`, then the picture area last, as `_build` does today, because `pack` cuts what was packed last:

| # | Area | Content | Shown |
|---|---|---|---|
| 1 | Row "Character" | `Character [Kanna v]` · `Profile [kanna-main v]` · `[Edit profile]` (P2) | always |
| 2 | Row "Map" | `Map: ellinel_1.csv` · `[Choose map...]` · `[Edit map]` · `Farm points: 5 stops, made for Kanna` or the reason they are missing · `[Edit farm points]` (P2) | always |
| 3 | Row "Run" | `What to run: (o) Farm ( ) Only walk the route` · `Minutes [30]` · `Laps [ ]`, each with its hint (2.3) · `Countdown [5] s` | always; Countdown only where 2.4 says so |
| 4 | Row "Control" | `[Start] [Stop]` · `[x] Also count party members as other players` (moved here because row 3 is full with the hints and Countdown) · right: for "Only walk" `Recording: on (about 1.0 GB per hour)` as today; for "Farm" `Recording: on (about 5.6 GB per hour)`, the sum of `session.RECORD_GB_PER_HOUR` (minimap video, 1.0) and the game pictures (4.6, B1a §2.8; a constant beside the first one) | always |
| 5 | Status line | `Status: <one text>` (wraps at the width that the button leaves) · right: `[History]` | always |
| 6 | Numbers row | live numbers of 2.6 | from the first `farm` event of a run until the next Start |
| 7 | Needs-a-look panel | 2.5 | while a file exists and no run is live, whatever is chosen under "What to run" |
| 8 | Picture area | idle live minimap / live route view / kept view, with "Back to live minimap" as today | always |
| 9 | Bottom area | Saved runs **or** the message list; `[History]` switches, and reads `[Saved runs]` while the messages show | always |

Why History replaces Saved runs in place: the app opens no window during a run (spec route-tab 5.12, root `CLAUDE.md`), so a `Toplevel` is out, and the picture with its side panel already needs 1098 of 1120 px (H155).
The rows of area 1 to 6 take about 210 px, Saved runs about 110 px, the message list 12 lines, about 200 px. On a screen lower than 1000 px the picture area shrinks first; area 1 to 5 never scroll away, so Stop is always reachable.

**What goes from the old Setup tab.** The console `Text` (its lines go to the message list), "clear console" (becomes `Clear` inside the message list), the scroll container of the Setup tab, and the five testing buttons of H136 with the code only they use (`mockSetupAgentEnvironment`, `_drawGraph`, `showPathToGoalNode`, the two character-node calls), which are still in `gui.py` on p2-bot although Hong decided their removal.
`draw blue node on character`, `draw orange node on character` and `clear drawn nodes on minimap` stay (H20, H136); they move into a small row directly under the idle minimap, hidden while a run view shows.

### 2.2 Messages: one status line and one list
`MessageLog`, pure:

```python
@dataclass(frozen=True)
class Message: at: datetime; text: str; error: bool        # text without trailing newlines, may have several lines
class MessageLog:                                          # Tk thread only
    MAX = 2000                                             # [first value] messages kept; a farm run writes well under 200 an hour
    def add(self, text: str, error: bool = False) -> Message
    def since(self, seq: int) -> list[Message]; seq: int   # so the widget appends only what is new
    def clear(self) -> None
```

`MessageList` is a read-only `tk.Text` with a scrollbar and a `Clear` button (greyed out during a run like every button but Stop, H64; mock-up 06 shows it usable by mistake), lines as `14:03:22  <text>`, following lines of one message indented. It follows the end unless the user has scrolled up. It is filled only while visible, plus once when it is opened, so a hidden list costs nothing in a run.
"Read-only" = the `<Key>` binding returns `"break"` except for Ctrl+C and Ctrl+A; a `state="disabled"` Text drops inserts silently (known trap, `setRunLocked`'s docstring).

**Every text goes through one of two functions of `MapleGUI`** (they replace `_printToGUIConsole`, whose callers, all in `gui.py` and one in `route_tab.py`, are switched over):

| Function | Status line | List | Used for |
|---|---|---|---|
| `tell(text, error=False)` | yes, unless a run is live | yes | everything the user caused or must know: map loaded, map refused, character not found, start refused, run ended |
| `note(text, error=False)` | no | yes | details: every `log` line of a session, capture lines, rune visits, tracebacks, Watch and recording trouble (H160), the whole text behind a shortened sentence (2.3) |

- While a run is live (from Start until `ended`) only `RouteTab` writes the status line. `tell` from anywhere else then behaves as `note`.
- A text of several lines (the bad-lines list of a map, H16) shows its first line on the status line, followed by ` (press History to see all <n> lines)`.
- **Minimap-search lines (H161, H196).** The 100 ms drain takes everything from `getattr(shared, "minimap_lines", None)` and calls `note` for each, idle or running. While no run is live the last of them also stands on the status line (H161, Hong): in place of the "Ready. …" text (also where that stands behind "Loaded map: …"), behind any other text (an end, a refusal, what is missing). A "searching" line stays until the minimap is found or the capture gives up; "Minimap found." and "Minimap found again." go after 5 s [first value], and the line reads as before. During a run they are in the list only. What Hong sees at once when the minimap is missing is also the message drawn over the picture ("Minimap lost: searching for it", `src/gui/minimap_lost.py`), and Start says it when pressed.
- Behind a `tell` that is no error ("Loaded map: ...") the status line shows the readiness text too, so it never hides why Start is grey.
- The readiness text (2.3) is not a message: it is written to the status line only, never to the list, because it repeats with every keystroke in a field.
- Every end text, start refusal and warning also goes to the list, so the list alone tells the whole story of a night.
- The startup notice "not administrator" (H82) is a `tell` with `error=True`.

### 2.3 The rows and what must be filled in
`SetupRows` keeps the `tk.Variable`s and gives one frozen value; `RouteTab` never reads a widget of the rows:

```python
@dataclass(frozen=True)
class Choice:                          # read on Tk at every readiness check
    kind: Literal["farm", "walk"]; class_key: str | None; profile: Path | None; map_csv: Path | None
    minutes: str; laps: str; countdown: str; count_party: bool
class SetupRows:
    def choice(self) -> Choice
    def problem(self) -> str | None    # first thing missing, as a sentence; None = Start may be tried
    def lock(self, locked: bool) -> None
```

- **Character.** Values = `d.name for d in CLASS_TABLE.values()` (B10's edit). Picking one calls the controller as today and refills the profile list. One entry in the table does not preselect it: today's start state is "no character" and a map load without one is a tested path (`PENDING_CHARACTER`).
- **Profile.** `list_profiles(folder: Path, class_key: str) -> list[ProfileEntry]` with `ProfileEntry(path, name, profile: Profile | None, error: str | None)`: every `profiles/*.json`, read with `load_profile`; one that is for another class is left out; one that cannot be read stays in the list as `<name> (cannot be used)`, because a file that silently disappears from the list is a question nobody can answer. Picking a broken one shows its `error` as the readiness text. If exactly one usable profile exists for the class it is chosen by itself. The list is read when a class is picked, when the box opens (`postcommand`) and after the editor saves; never during a run.
- Picking a profile fills Minutes with `profile.minutes` (empty when `None`). A number in the field wins at Start. An empty field means the profile's value, because the session takes `settings.minutes or profile.minutes` (B2b §2.5). Beside the fields stand hints: Laps `(empty = until stopped)`; Minutes `(empty = no limit)`, and for "Farm" with a profile that has minutes `(empty = 30, from the profile)` with that profile's number. Laps is emptied for "Farm" and set to 1 for "Only walk" (H83) when the kind changes.
- **Map.** As today: file dialog, `controller.loadMap`. After a load or a change of class the line "Farm points" is worked out: `load_farm_file(farm_path_for(map, class_key), node_map, class_key)`; success → `Farm points: <n> stops, made for <class name>`; the file is missing (`not path.exists()`) → `Farm points: none`; any other failure → `Farm points: not usable`. The sentence for a failure stands on the status line (table below). It needs both the map and a class. It is worked out again when the app gets the focus back while idle (files can be made by `tools/map_setup.py`) and before Start.
- **What to run.** "Farm" is the default. "Only walk the route" is today's plain walk (`RunSession` with `make_watcher=Watcher`) and needs no profile and no farm file. It stays because it is the one run that works for a map without farm points, it is what `tools/route_tab_sim.py` and its tests drive, and Hong's supervised walks use it. It is never for an empty chair (H187), and the needs-a-look file blocks it like a farm run (2.5).

`problem()` checks in this order and stops at the first: field values (`validateSettings`), character, class cannot walk, map, map editor or profile editor open, and for "Farm" also profile chosen, profile usable, farm points usable, then minimap found. Texts:

| Missing | Status line |
|---|---|
| Character | `Choose a character first.` |
| Map | `Choose a map first.` |
| Profile, none exists | P1: `There is no profile for <Kanna> yet: the file that says which key each skill is on belongs in the folder <full path of profiles/>. Ask Claude to make it there.` / P2: `There is no profile for <Kanna> yet. A profile says which key each skill is on. Press Edit profile to make one.` |
| Profile, not chosen | `Choose a profile first.` |
| Profile broken | `This profile cannot be used: <error>` |
| Farm points, file missing | `There are no farm points for this map and <Kanna> yet. ` + P1: `Ask Claude to make them.` / P2: `Press Edit farm points to make them.` |
| Farm points, any other failure | `The farm points of this map cannot be used: <sentence>. ` + P1: `Ask Claude to repair them.` / P2: `Press Edit farm points to repair them.` `<sentence>` = `farmSentence(text, path)`, below; the whole text goes to the list with `note`, once per change |
| An end nobody has looked at (2.5) | `Look at the game first, then press "I have looked at the game".` `RouteTab` writes it before it asks `problem()`, for both kinds |
| Editor open | `Close the map editor before Start.` (likewise the two others) |
| nothing, "Farm", `focus = "auto"` | `Ready. Press Start, then take your hands off the mouse and the keyboard: any touch stops the bot. Helix brings the game to the front by itself.` |
| nothing, "Farm", `focus = "manual"` | `Ready. Press Start, click the game before the countdown ends, then take your hands off the mouse and the keyboard: any touch stops the bot.` |
| nothing, walk | `Ready. Press Start, then click the game. Stay at the PC: a walk does not see windows over the game, and it does not stop when you use the mouse.` |

**`farmSentence(text, path) -> str`** (`run_texts.py`, pure): the texts of B8 are written for agents too, so some carry the file's path in front and a command at the end. A refusal of B8's reader (B8 §2.1) reads `<path> cannot be used:`, then one line `  - <problem>` for each problem, then `How to fix it: ...`. `farmSentence` cuts it at `\nHow to fix it:`; the problems are the lines that start with `  - ` (without that start); the first is shown and the others are counted. A text with no such line (a missing file) is the text without `<path>: `. For the texts of `validate_farm` it removes the path in front, keeps the text only up to the first `;`, and leaves out every sentence that contains `python ` (B8 §2.2 ends two of its texts with one). Also used for the reason `farm_file` in 2.7. Example: the problem `the map file wild_boar_land.csv has changed since this farm file was made` is shown as it is, with no path and no command.

`validate_farm` is **not** run for the readiness line: it needs the route graph and the kit and is part of `ready()` (B6b step a). Its sentences reach the user as the end text of that start.

### 2.4 Start, states, stop
*As built (A3):* until M2 has proved the Alt+Tab, `ALT_TAB_PROVED = False` in `setup_rows.py` makes the app run `focus = "auto"` as "manual" (`FarmSettings.focus="manual"`), and the row "What to run" says so; the auto rules below are built and wait for that constant. The ready and the running text of a farm run also ask him to watch the game and to press F12 at a bot test Helix does not know (H252). "What to run" has a row of its own, because with it the limits were 1281 px wide in a window of 1120. The recording label says 5.2 GB per hour (0.6 measured for the minimap, RT-13, and 4.6). B7-4: the build costs 0.1 s once (the import of the rune part), so it stays on Tk.

**Start** (`startRun`) for "Farm": the same guards in the same order as today (no worker, not closing, elevated, capture has not given up, `problem()`, minimap not lost, character found, disk space, run folder free). New between "capture" and `problem()`, for both kinds of run: the needs-a-look file is read again (2.5). Then, for "Farm":

```python
settings = FarmSettings(profile=c.profile, map_csv=c.map_csv, farm_file=farm_path_for(c.map_csv, c.class_key), out=out,
                        laps=laps, minutes=minutes, countdown_s=0.0 if profile.focus == "auto" else countdown,
                        seed=None, unattended=False, looked_at=None, count_party=c.count_party)
made = make_farm_session(settings, shared, capture_running=True, on_event=self._events.put, log=self._postLine,
                         may_walk=self._mayWalk, sigint=False)
```

`Failure(text)` → `tell("Could not start: <text>", error=True)`, no worker, controls stay free. `unattended` is always False here: a click is a person (§4.6, point 3). For the same reason no agent ever presses this button in the game (H187): this start asks neither for 10 idle minutes nor for the proofs nor for the look at both monitors. Agents start runs in the game from the command line, and the app's Start only in the simulator.
`RouteTab` gets one more injectable, `make_farm: FarmFactory = make_farm_session`, next to `make_session`, so tests and the simulator tool need no board. Everything after it (garbage collection off, lock, worker, view) is shared code for both kinds; `self.session` is a `RunSession` either way.
`count_party` goes into `FarmSettings` as well (B2b §2.5 has the field); the call above gets `count_party=c.count_party`.

**The build of a farm session on the Tk thread** reads a profile and builds objects, no models: the kit, the icon and the models load in `prepare()` on `route-run` (§3.1, step 3). So the window does not freeze.

**States** (`RouteTab.state`; new: `starting`):

| State | From → by | Status line | Enabled |
|---|---|---|---|
| `not_ready`, `ready` | readiness | 2.3 | everything that applies |
| `connecting` | Start | walk: `Connecting to the board...`; farm: "Hands off" below | Stop |
| `countdown` | event `countdown` (only with a countdown above 0) | walk: as today; farm: "Hands off" below | Stop |
| `starting` | farm only: the event `status` whose text begins with `Starting` (B2b posts it first thing in `ready()`, once the board is connected and a countdown is over); every other `status` means `connecting`, as today | "Hands off" below | Stop |
| `running` | event `running` | farm: `Running. Keep your hands off the mouse and the keyboard: any touch stops the bot.` / walk: today's text; then players text and warnings (H160) | Stop |
| `stopping` | Stop | as today | nothing |
| `ended` | event `ended` or the watchdog | 2.7 | everything that applies |

**Hands off.** B6b §1.3 asks for it: "In every farm run, also one started in the app, any touch of mouse or keyboard after step c ends the run with 23. So from the click on Start on, the tab says: 'Take your hands off the mouse and keyboard. Any touch stops the bot.' With `focus = "manual"` the click into the game must happen in the countdown." So he must have read it before the run takes the keyboard: it stands on the ready line (2.3) and from the click on Start on. The tab writes these texts itself (`run_texts.py`); in a farm run the events only tell it the state:

| State | `focus = "auto"` | `focus = "manual"` |
|---|---|---|
| `connecting` | `Connecting to the board. Take your hands off the mouse and the keyboard now: any touch stops the bot.` | `Connecting to the board. After that a countdown starts: click the game then.` |
| `countdown` | does not come | `Click the game now, then take your hands off the mouse and the keyboard: any touch stops the bot. Starting in 5 ... 4 ... F12 stops.` |
| `starting` | `Starting: Helix checks the game picture and brings the game to the front. Keep your hands off the mouse and the keyboard: any touch stops the bot.` | `Starting: Helix checks the game picture. Keep your hands off the mouse and the keyboard: any touch stops the bot.` |

The sentence comes earlier than the rule on purpose: a touch before step c is forgotten (B6b §2.4), so the hand that has just clicked Start ends nothing, but a mouse still in motion at step c does. The texts name no time.
**How long `starting` lasts** (B6b §2.2, §2.4, §2.9): step b takes 1 to 5 s, step c at most 5 s; the search for the game window with Alt+Tab is over after about 23 s at the latest; the proof with the arrow keys usually takes 3 to 8 s, and after 20 s it sends no new tap. So usually about 10 s, and in the worst case about a minute. The tab sets no limit of its own: every loop in there asks whether the run was stopped, so Stop, F12 and closing the window work the whole time.

**The rule "the app got the keyboard, so stop" (H64, `rereadFocus`) must rest while the board presses Alt+Tab.** The board goes through the windows one by one, Helix among them (§5, up to 7 tries). When it lands on Helix, Tk reports the keyboard, `rereadFocus` sees a rise and would end the run as "you clicked the app". So with `focus = "auto"` a rise counts only in the state `running`; in `connecting` and `starting` it only sets the flag. From step c on, a real click is caught by the watch for a person (any window, not only this one), and step 12 of §3.1 asks `may_walk` once more after the focus pass. Before step c no key goes out.
In `connecting` and `starting` a rise first drains the queue and then asks the state again, as `rereadFocus` does today for `connecting`, so a `running` that waits in the queue is not mistaken for a start.
**When `running` is read in a farm run with `focus = "auto"` and `app_has_keyboard` is set, the tab calls `session.stop("app_focus")` at once.** Without this a rise between `may_walk`'s answer and the drain of `running` would be lost for the whole run, because no second rise comes. If the drain inside `rereadFocus` has already called it, the second call does nothing (`StopControl.trigger` keeps only the first).
With `focus = "manual"` a rise counts in `countdown`, `starting` and `running`; for walks in `countdown` and `running`, as today.
The flag `app_has_keyboard` itself is always kept up to date, because `_mayWalk` reads it.

**A tap of the proof that lands in Helix must do nothing.** The proof sends arrow keys only (§5). Every field, list and box is disabled from Start on, and a disabled Tk widget ignores keys; the message list only moves its cursor. So no `focus_set` is needed, and it stays banned (`tk_bans.py`, spec route-tab 5.12).

**Stop.** `session.stop("button")` as today. In a farm run moving the mouse to the button already ends the run as `human_input`; both ends are planned ends (§4.6 list), so it does not matter which comes first. The text for `human_input` says so (2.7).

**After the keys are released** the session still takes its final look (2 s, up to 3 s when one picture could not be read) and may play a sound (3 s at most, B6a §2.7) before `ended` comes: 2 to 3 s, up to 6 s with the sound. The state stays `running` or `stopping` meanwhile. The window close wait (`CLOSE_WAIT_S` = 10 s) already covers it.

**Threads.** As today: `route-run` puts events and lines on queues; the drain (`POLL_MS` = 100 ms) is the only reader, in the order lines, minimap lines, events. No new thread. `load_profile`, `load_farm_file` and `read_needs_look` run on Tk, only while idle; each reads one small file.

### 2.5 The needs-a-look panel
`read_needs_look()` is called when the tab starts, after every end of a farm run (by the event or by the watchdog), when the app gets the focus back while idle, in `startRun`, and after a click on the panel's button. Not in the 100 ms drain: on Windows an open file makes B6's `os.replace` fail (B6a 2.5).
`RouteTab(..., state_dir: Path | None = None)` hands its folder to both functions; `None` = `route_tab.STATE_DIR`, imported from B6a and read when the tab is built, so one `monkeypatch.setattr(route_tab, "STATE_DIR", tmp_path)` covers every test.

| Answer | Panel | Start, for both kinds |
|---|---|---|
| `None` | hidden | allowed |
| `state == "ended"` | title `The last farm run needs a look`; `happenedText(needs)`, below; `lookText(needs.look)` as second line; `Run: <local start as in Saved runs>, ended <local time>`; the picture; button | refused |
| `state == "running"`, a farm run of this window is live | hidden | (Start is locked) |
| `state == "running"`, else | title `An earlier farm run did not end properly`; `Helix was closed, crashed or lost power during that run, or the run is still going in another window. Look at the game, and at other Helix windows, before you go on.`; plus `The note about the last run cannot be read.` when the file could not be read (`needs.detail` is not empty then; B6a's `detail` itself goes to the list with `note`) | refused |

- **`happenedText(needs)`** = the same look-up as `endedText` (2.7, steps 2 to 5), column "What happened", without "Ended:" and without advice, with `needs.code`, `needs.reason` and `detail`, `trigger_source`, `error` and `stop` from `stop.json` in `needs.run_folder`. `needs.detail` is used only (a) when it is exactly `An agent asked for the stop.`, which then stands alone, or (b) when `stop.json` cannot be read and `needs.detail` does not contain `(exit `. Without `stop.json` and with code 0: `The run had ended as planned.`; any other row that needs a missing value: its "else" sentence, or `The run stopped for safety.` Reason: B6b's `close_run` fills `needs.detail` with `The run ended with <reason> (exit <code>).` whenever the session had no detail of its own, which is no sentence for Hong.
- **`look` is not shown as it is.** `run_texts.lookText(look)` turns it into a sentence; the first match by the start of the text wins:

| `look` begins with | Second line |
|---|---|
| `clear` (also `clear (one picture could not be read)`) | `In the 2 s after the end nothing lay over the game.` |
| `not clear: window` | `In the 2 s after the end a window lay over the game.` |
| `not clear: covered` | `In the 2 s after the end a part of the game's display was covered.` |
| `not clear: no fresh picture`, `not clear: the pictures stopped` | `After the end no new picture of the game came.` |
| `not clear: the character is dead` | `The character was dead at the end.` |
| `not clear: cannot tell` | `Helix could not see whether the character was alive.` |
| empty | no line |
| anything else | `The look at the game after the end was not clear.` |

When `look` ends with `; something lay over the game`, ` Something lay over the game as well.` is added.

- The start time comes from `session.json` of the run folder like the labels of Saved runs, the end from the file time of `stop.json`; one that cannot be read is left out. The panel of a run that was cut off has this line too, so that two such runs don't look the same; a run that ended before it wrote `session.json` shows the note's `written_at` as its start.
- The picture is `needs.picture`, shrunk to fit 352x198 (aspect kept; at 480x270 a window 800 px high cut off the game's title and status bar, A5), loaded with PIL in a `try`; missing or damaged → `There is no picture of the end.` It is loaded once per file content, not per refresh.
- Button `I have looked at the game` → `clear_after_person_looked()`. Just before it the note is read once more: when it is not the one the panel shows (cleared elsewhere and written by another run meanwhile, or ended while the panel said "running"), the panel takes the new one, nothing is cleared, and he is told `The note about the last run has just changed. Read it again before you press the button.` The same when the panel itself took another note since his last click (the click that brings the window back reads the note before the button is let go). After the click `read_needs_look()` is asked again, whatever the answer was; `None` → the panel goes (an agent may have removed the file meanwhile) and the readiness text comes back. A file is still there after a `Failure(text)`: `tell("The note about the last run could not be removed. Press the button again.", error=True)`; `<text>`, a Windows error, goes to the list with `note`; the panel stays.
- The panel stands above the picture area and pushes it down; the live minimap stays visible, so he sees both the end of the run and the game now.
- Pressing Start, for either kind, while the file exists (it appeared since the last read): the panel shows, status line `Not started: look at the game first, then press "I have looked at the game".` Nothing else happens.
- `clear_after_person_looked` is called from this button only. No agent presses it (H186): the app takes a click for a person, so every mode of `tools/route_tab_sim.py` and every test that builds a `RouteTab` uses a temporary `state_dir`. Otherwise a real block on this PC would turn them red.
- **"Only walk the route" is blocked too.** H186: until the end has been looked at, no key is sent in the game; a walk sends keys and has fewer stop rules than a farm run. One click by the person who is there frees both. So the panel shows in that mode as well: with it hidden, nothing would tell him why Start is grey.

### 2.6 Live numbers
One row of labels, updated from the newest `FarmStatus` of a drain (older ones in the same drain are skipped); `None` shows as `?`.

`Farming · lap 12 · HP 82 % · MP 64 % · level 53 · EXP +1,058,200 (2.5 million per hour) · 412 attacks and skills · 6 potions · runes solved: 1`

- `mode`: `Farming` / `Solving a rune`. `rune.present` in mode `FARM` adds `· a rune is on the map`.
- `exp_per_hour`: below 1 million with thousands separators, from there `2.5 million per hour`; `None` → `EXP per hour: not known yet`.
- `exp_gained` `None` → `EXP: cannot be read`. That is a warning too, and B2's rule ends the run if it lasts (`no_exp`).
- `t_ns` older than 5 s while `running` → the row turns grey and ends in `· last news 7 s ago`. It is a display rule only. At up to two events a second, 5 s without one mean the run thread is busy (rune burst) or stuck; the stop rules are B6's.
- After `ended` the row keeps the last values, with `Farmed for 30 min` in place of the mode; duration, EXP and laps then come from `farm_summary.json` when it can be read (B9: `exp_gained, exp_per_hour, minutes, laps, runes_solved, code, reason`), else from the last `FarmStatus`.
- `rune` events: `note(event.text)`. `farm` events never write a message.

Saved runs: a farm folder's label gets ` · farm, <minutes> min, +<exp> EXP` from `farm_summary.json`; missing file or field → the part is left out. The replay opens as today.

### 2.7 Every end in one plain sentence
Rule (H151, H196): first what happened, then what Hong can do. No exit code, no reason word, no command, no file name of a code kind. `run_texts.py` builds it as `Ended: <happened> <do>`, `Could not start: <happened> <do>` or, for a sentence that begins with `Not started:`, that sentence alone.

`endedText(code, text, folder, first_error, looks: bool, ran: bool, farm: bool, auto: bool)`; `ran` = a `running` event came in this run; `farm` = a farm run of either kind (asked for by the row `cancelled`); `auto` = one with `focus = "auto"` (asked for by the row `countdown_focus`). The start of the sentence: a row that begins with `Not started:` stands alone; else `Ended:` when `ran` or `code == 0`; else `Could not start:`.
The sentence itself is looked up in this order; the first match wins:
1. `code is None` or the watchdog: as today, "the console box on the Setup tab" becomes `Press History to see the details.`
2. `stop.json` has a `detail` (shared change 1): `<detail> <advice for the reason>`; for `farm_file` the detail goes through `farmSentence` (2.3).
3. Reason in the reason table (it is looked up before the code: 5 and 12 have several reasons).
4. Code table. 5. `The run ended for a reason this window does not know. Press History to see the details.`

**`detailText(detail)`** (`run_texts.py`, pure) goes over every `detail` before it is shown on the status line or in the panel: it takes out ` (<X>)` when `<X>` is a name in capitals of five or more letters or `_`, `error <n>`, or begins with `docs/`; cuts ` stopped working: <text>.` to ` stopped working.`; makes the first letter large and ends with one full stop. When something was taken out, the whole text goes to the list with `note`. B6b's own sentences carry none of this (B6b writes the name or number to the log, its 2.1 and 2.2); `detailText` catches what comes from elsewhere:

| Written by | Text there | Hong reads |
|---|---|---|
| B6a 2.1 `WATCH_DEAD` | `The watch for other players stopped working: KeyError('x').` | `The watch for other players stopped working.` |
| B2a `link_failed` | `the board refused three key presses in a row (REJECTED)` | `The board refused three key presses in a row.` |

Rows marked D without a `detail`: `other_player` → `Another player was seen on the map.` (a plain walk, H164: OTHERSTOP264 ends it with 15 but without a `StopReport`; when OTHERSTOP's own sentence names a time, that one); `no_way` → the text under `error` in `stop.json` (B10 writes it there); every other one → `The run stopped for safety.`

`first_error` is the first line with `error=True` that begins with `error: ` in this run (the link's own `Bluetooth: ...` lines come before it). Codes 2, 3, 4, 5 and 9 have no reason in `stop.json` (early returns). From it are taken `error: ` and what the session puts in front (`connect failed: `, `no first frame: `, `character not found on the minimap: `). **It is shown only for code 5 without a reason,** where it is the sentence itself: only up to the first `;`, first letter large, one full stop at the end; without a `first_error` the sentence is then `The map, the route or the picture of the character did not load.` (One other case of code 5: 2.11, the needs-a-look file.) For 2, 3, 4 and 9 `first_error` is often the text of a program error, so it is not shown: the row's two sentences stand, followed by ` Press History to see the details.` (`DETAILS_STEP`, A1); `first_error` is in the list anyway. One exception, code 4: when what is left of `first_error` begins with `The board has older firmware` or `The board has newer firmware` (B4 §2.4; the first ends in a file name), the two sentences are `The program on the keyboard board does not fit this version of Helix.` and `Ask Claude to update the board.`

| Code | Reason | What happened (from `detail` where marked D) | What to do |
|---|---|---|---|
| 0 | `max_laps` | `All laps are done.` | |
| 0 | `stopped`/`timer` | `The time limit was reached.` | |
| 0 | `plan_done` | `The measurement is finished.` | |
| 0 | `stopped` by `hotkey`, `button` | `You pressed F12.` / `You pressed Stop.` | |
| 0 | `cancelled` by `hotkey`, `button` | `You pressed F12 before the first key.` / `You pressed Stop before the first key.` In a farm run the arrow keys of the focus proof (with `auto` also Alt+Tab) may already have gone out, so there `... before the bot began to farm.` By `sigint`: `The run was stopped with Ctrl+C before the first key.`, in a farm run `... before the bot began to farm.`; `stopped` by `sigint`: `The run was stopped with Ctrl+C in its console.` (a run from the command line; the panel shows it) | |
| 0 | by `window_close` | no text, as today: the window closes | |
| 0 | by `app_focus` | `You clicked this app, so the run stopped.` | `Press Start to run again.` |
| 0 | by `countdown_focus` | auto: `Not started: this Helix window was in front instead of the game.` manual and walk: `Not started: the game was not in front when the countdown ended.` | auto: `Press Start, then take your hands off the mouse and the keyboard.` manual and walk: `Press Start, then click the game before the countdown ends.` |
| 0 | by `agent` | `Another program asked this run to stop.` | `Look at the game, then press "I have looked at the game".` |
| 1 | `link_down` | D, else `The keyboard board stopped answering.` | `Check that the board has power and that Windows shows it as connected, then press Start.` |
| 2 | none | `The folder for this run could not be written.` | `Check that the disk is not full.` |
| 3 | none | `The minimap or the character on it was not found.` | `Show the game with its minimap on the captured monitor, then press Start.` |
| 4 | none | `The keyboard board did not connect.` | `Check that the board has power and that Bluetooth is on, then press Start.` A board with older or newer firmware has its own two sentences, above (§4.4, H151) |
| 5 | none | `<first_error>`, see above | `Repair what the sentence names, then press Start.` |
| 5 | `no_way` | the text under `error` in `stop.json` (B10): the class cannot walk one leg, both stops named | `Open the map in the map editor. It marks the place without a way, and every place where it needs an answer from you.` |
| 5 | `farm_file` | D through `farmSentence` (first problem; `And <n> more: press History.`) | P1 `Ask Claude to correct the farm points of this map.` / P2 `Press Edit farm points to correct them.` No advice when the sentence names its own repair: `the game shows`, `Helix has no picture of the minimap`, `in the map editor and save the map`. |
| 5 | `not_measured` | cannot happen here: only for unattended starts | |
| 5 | `camera_scrolls` | cannot happen here: only for unattended starts | |
| 6, 7 | `error` | `Helix itself failed during the run.` | `Press History and send the text to Claude.` |
| 9 | none | `Helix could not listen for the F12 key.` | `Close Helix and start it again.` |
| 10 | `off_map` | `The character stood at a place the map does not know.` | `Check that the right map is chosen and that the character is on it.` |
| 10 | `off_graph` | `The character stood at a place from where the map has no way on.` | `Add a node there in the map editor.` |
| 10 | `no_position` | `The character was not found on the minimap any more.` | `Check that the minimap is open and not covered.` |
| 12 | `bad_minimap` | `The minimap picture was unusable for 10 s in a row.` With sizes in `error`: `The minimap changed size during the run: it was <w>x<h>, now it is <w>x<h>.` (H162) | `Check that the minimap is open, not covered and has its old size.` |
| 12 | `capture_broken` | today's sentence with the error (H156); a farm run's leaves out `No key was sent while it was down.`, because it may press on a picture up to 2 s old | `Close Helix and start it again if the minimap does not come back.` |
| 13 | `unreached` | `The character did not reach stop 5 in 3 tries of 20 s each.` | `Check that the game is in front and that nothing holds the character, or move that stop in the map editor.` |
| 14 | `no_route` | today's sentence, "rune_dy_px" left out | `Add a node near the rune in the map editor.` |
| 15 | `other_player` | D | `Press Start again when you are alone on the map, or change the channel first. If it was a member of your party, untick "Also count party members as other players" before you press Start.` |
| 20 | `died` | D | `Revive the character, bring it back to the map, then press Start.` |
| 21 | `unknown_window` | D | `Look at the game now. If it shows a test, answer it yourself at once: Helix cannot do that. Then press "I have looked at the game".` |
| 23 | `human_input` | D | `The bot stops at any touch of the mouse or the keyboard. To go on, press Start and take your hands off.` |
| 24 | `focus_lost` | D | `Close or move whatever came in front of the game, then press Start.` |
| 24 | `no_focus` | D | `Click the game once, then this app, and press Start.` |
| 25 | `no_exp` | D | `Check that monsters are there, that the attack key is right and that the character is not stuck.` |
| 26 | `rune_unsolved` | D | `Solve the rune by hand, then press Start.` |
| 27 | `supplies` | D | `Fill up the potions and check the potion key in the profile.` |
| 28 | `hud_unreadable` | D | `Check that the whole game is visible, with its status bar at the bottom.` |
| 29 | `watch_dead` | D | `Press Start again. If it comes back, press History and send the text to Claude.` |

- When the needs-a-look file exists after the end (`looks`), ` Look at the game, then press "I have looked at the game".` comes between what happened and the row's advice (Start is grey until that click), unless the row's advice names the button already (rows `agent` and `unknown_window`, and the sentence of 2.11 for code 5).
- When the Bluetooth link broke and its repair could not lift every key (B4 2.7a), the session puts `These keys may still be down for Windows: <keys> (<why>). Press and release each of them once on this PC's own keyboard.` behind the `detail`. The app takes that off before it looks for the row, and says it, without `(<why>)`, right after what happened: `Ended: The keyboard board stopped answering. These keys may still be down for Windows: left Alt. Press and release ...`. The panel says it too.
- **The number of the stop (13).** Stops are counted from 1 everywhere the user sees them, as the walker's line, the editor and B8's sentences do. The session writes `"stop": 5` into `stop.json` (shared change 1); without the field the sentence says `its next stop`.
  The number is `(0 if lap == 0 else (leg + 1) % len(rotation)) + 1` of the last `LegRecord`, the same rule as `FarmPlan.stop_for`. A leg walked again keeps its numbers (H153), so all three tries give the same stop.
- Warnings while running are today's warnings (H160, and H164's when the player watch failed) and, for a farm run, one more: `Helix cannot look for runes in this run, so it will not solve any.` when the rune watch failed (B2b posts it as `warning`).

### 2.8 The live view and saved runs
Unchanged from today: view built at `running`, kept after the end, "Back to live minimap". Casts are not drawn in P1: `steps.jsonl` has no line for them, and the viewer is a leaf over files. A `tk.Text` that grows and one row of labels are the only new widgets that change during a run; both are cheaper than the view.

### 2.9 Editors (phase 2)
Both open only while no run is live and are `tk.Toplevel` windows like the map editor (`MapleGUI.map_editor` pattern: one instance, dirty mark, question on close with unsaved changes). Start is refused while one is open.

**Profile editor (E1).** Built from the class data alone, no line in it knows a class (H198):

| Part | Made from | Fields |
|---|---|---|
| Head | `CLASS_TABLE` | name, class (fixed after creation), level |
| Moves | `moves_for(data, level, ...)` | one key picker per key the `MoveSet` needs (B3's table: jump always; teleport; up) |
| Skills | `rows_for(kit, level)`, kit order | per skill: on/off, key, order, cooldown, duration (grey when the kit has none). Kinds in `NOT_BUILT` are shown greyed with `Helix cannot use this skill yet: <text>` |
| Skills above the level | rest of the kit | folded list `Later: Summon Tengu from level 60` |
| Other keys | `Profile` | interact, pick up (needed when loot = "key"), HP potion, MP potion (`none` = a pet drinks) |
| Limits | `Profile` | HP below, MP below, HP before a rune, minutes, solve runes, loot, focus |
| Hints | `ClassData.game_settings` | plain text: what must be set in the game |

- The key picker is a list of `KEY_NAMES` without the arrow keys. It does not listen to a pressed key: Tk's key names differ from the board's, and a wrong translation would be silent.
- Save: `save_profile`; its `Failure` names the entry and shows at the bottom of the editor. Then `kit_for(kit, profile)`: a `Failure` is shown as a warning, saving stands (B3: such a file can be loaded and repaired). `New` = `new_profile(class_key, name, level)`, name asked in a field. `Copy` = the same profile under another name. There is no delete button; deleting a file is Hong's act in the folder.
- A change of level rebuilds "Skills" from the unsaved values; a key on a skill that is no longer in the level's rows stays and is marked, because `kit_for` would refuse it with a sentence.

**Farm-point editor (E2).** `maps/<stem>.<class_key>.farm.json` for the chosen map and class. Left the minimap picture at double size with the stops numbered from 1, portals and the safe spot; right a table: stop, position, attacks (0 to 20), facing (left, right, as she arrives), attack on the way (0 to 100 %), skills to place here (only kit rows whose `lives` is "placed").
- No file → `default_plan(...)` is offered with `Make farm points for this map`. Failure of step 4 (map changed): `load_farm_file` fails for exactly that file (B8 §2.1), so the tab reads it with `read_farm_file` (steps 1 to 3b) and hands that plan to `restamp` (*Map saved again*, below). When `restamp` fails too, its `Failure` names the stops that differ, and then only `Start again from the map` is left; it takes the old values from the same plan.
- Clicking the picture while `Mark portal` or `Set safe spot` is on places it; the safe spot snaps to the nearest outlined node (B8: it must be a node of the map's file, never one Helix added).
- `Check` and Save run `validate_farm`; problems are listed, a click on one selects its stop. Saving with problems is allowed, starting is not (`run_start_checks` step a). `farm_notes` lines stand below as hints.
- Picture: the live minimap when its size equals `minimap_size`, else a grey field of that size, so points can be edited with the game closed.
- Table column "Monsters near" (`spawn_points`, 0 or more; the stop with the most gets the extra attacks). Below the table one line from `score_plan` (B8): `Expected with these points: about <n> monsters per hour.`
- *Map saved again.* When `load_farm_file` fails only because the map file changed, the tab first compares the CSV's `# minimap_size` with the farm file's `minimap_size`, as the tool's `restamp` command does (B8 §2.1, H210); when they differ it saves nothing, the points count as not usable, and the line reads `The map was saved again with another minimap size: <w>x<h> now, the farm points were made for <w>x<h>. Make them again with Start again from the map.` With equal sizes the tab calls `restamp` by itself; it succeeds when every stop's blue node has the same x and is at most 6 px above or below it (B8 §2.1). Then the points are saved and one line goes to the list: `The map was saved again. Its farm points still fit, so Helix kept them.`, and when heights changed ` Stops 3, 4 and 5 moved up or down with the floor.` and when the map has portals ` The portals stay where they were: check that each still lies on its floor.` and, when the safe spot is lost, ` The safe spot is no point of the map any more: set it again.`
- `Start again from the map` keeps the values of every stop with an old stop at the same x and at most 6 px above or below (the nearest one) and gives the others the values of `default_plan`; the changed stops are listed: `New or moved, please check: stop 3, stop 7.`

### 2.10 Another class
Adding Hero (B10: `hero_moves.py`, `hero_kit.py`, one line in `CLASS_TABLE`) changes no line of this unit: "Hero" stands in the class list, its profiles in the profile list, `maps/<stem>.hero.farm.json` is looked for, `no_way` names Hero. In the editor the move row shows only "jump" (no teleport), the skills are Hero's rows, `game_settings` his hints. Test: a made-up class put into the table with `monkeypatch.setitem` runs through picker, start with a fake session, and the editor.

### 2.11 Errors and late inputs
| What | Result |
|---|---|
| `make_farm_session` gives `Failure` | status line and list, no worker |
| It raises | as today for a worker that cannot start: controls back, traceback in the list |
| Worker dies without `ended` | today's watchdog text; the needs-a-look file still says "running", so the panel shows its second form |
| `profiles/` missing | empty list, sentence of 2.3 |
| Profile or farm file changes on disk between choice and Start | read again by `make_farm_session` and `ready()`; the run uses the file as it is then |
| `RunEvent.data` is not a `FarmStatus` | ignored (`isinstance`), so an older session cannot break the drain |
| No `farm` event ever | numbers row stays hidden |
| A person touches the PC in `starting` | the run ends as `human_input`: `Could not start: <what was touched> ...` with the advice of 2.7 |
| Not elevated, capture gave up | Start refused as today; the hint about the needs-a-look panel does not appear |
| Code 5 without a reason while `read_needs_look()` is not `None` (the file appeared between Start and B6b's `refuse_start`, whose text names a folder, and the advice of code 5 names no repair that exists) | `Not started: look at the game first, then press "I have looked at the game".`; `first_error` is in the list |

### 2.12 Mock-ups (`b7-mock/`, open in a browser; all share `style.css`)
`index.html` links to: `01-first-start.html` (nothing chosen, game not found), `02-ready.html`, `03-starting.html`, `04-running-farm.html`, `05-running-rune.html` (with a warning), `06-running-history.html` (message list open during a run), `07-ended-time-limit.html`, `08-ended-stop5.html`, `09-needs-look.html`, `10-needs-look-crash.html`, `11-refused-farm-points.html`, `12-only-walk.html`, `13-profile-editor.html`, `14-farm-editor.html`, `15-no-farm-points.html` (the usual first sight on a new map), `16-only-walk-needs-look.html` (the panel blocks the walk too). They fix order, words and what is greyed out, except that 03 to 06 show `History` (`Saved runs`), `Open`, `Refresh` and `Clear` usable during a run by mistake: every button but Stop is greyed out then (H64), and messages that were open at Start stay open; colours and fonts are Tk's own. All but 13 and 14 show phase 1, so `Edit profile` and `Edit farm points` are not in them; phase 2 puts them at the end of rows 1 and 2. Numbers and coordinates are examples.

## 3. Traps in the code it touches
- `MapleGUI.minimap_canvas is not None` is the test for "minimap found" (`RouteTab._minimapFound`, `_minimapReady`, `_readinessInputs`), and the canvas is a child of the Setup tab's scroll frame. With one tab there must be one minimap picture, not two: `LiveMinimap` (`src/gui/live_minimap.py`) stays the shown one, and "a first frame came" becomes a flag of its own (`MapleGUI.minimap_seen`). Do this first (A2a); everything else hangs on it.
- `isSetupTabShown()` decides today whether the Setup minimap is redrawn. It goes with the Notebook; the idle picture is redrawn only while no run view shows (spec route-tab 5.7).
- The node buttons draw on the old canvas in its scale (`drawBlueNodeOnCharacter`); on `LiveMinimap` the coordinates need its scale.
- `_endWithoutEnded`, `_readinessInputs` and `_written`: a Start refusal stays on the status line only while the readiness inputs are unchanged. Every new input (profile, kind, farm-point line, needs-a-look) must be in `_readinessInputs`, or the refusal is wiped or never goes.
- `endedText` reads the reason before the code, except codes 6 and 7. Exit 5 has four meanings now.
- A disabled `tk.Text` drops inserts silently.
- `focus_get()` raises `KeyError` for a Combobox's drop-down list (`rereadFocus` handles it); two more Comboboxes make it more frequent.
- `tests/controller/tk_bans.py` (`focus_problems`) reads the syntax tree of `route_tab.py` and refuses `Combobox`, `Toplevel`, dialog modules, `focus_set`, `focus_force`, `lift`, window styles. Run it over the new files too: `messages.py`, `farm_panel.py`, `run_texts.py` must be clean; `setup_rows.py` may give only its `Combobox` finds.
- `tests/farm/conftest.py`'s guard on the real `STATE_DIR` (B6a) covers `tests/farm` only; the tests of the tab lie in `tests/controller` and `tests/route`.
- `tools/route_tab_sim.py` selects `gui.notebook` and builds `RouteTab(parent, gui, make_session=...)`; it must choose "Only walk".
- Garbage collection is off during a run and collected on Tk (`startRun`, `GC_EVERY_POLLS`): no `PhotoImage` may be made outside Tk, and the needs-a-look picture is dropped before Start.
- Zoom (`_captureBaseFontSizes`) walks the fonts once at start; rows built later must use the named fonts.
- Texts that name "the Setup tab" or "the console box" are in `route_tab.py`, `minimap_lost.py`, `runtime.py` (`CAPTURE_GAVE_UP_TEXT`) and in B10's `no_way` sentence. `git grep -i "setup tab\|console box" -- src` must be empty at the end of A2b.
- `StopControl` source names `app_focus`, `button`, `window_close` are on B6a's closed list; do not rename them.

## 4. Build plan
Built last in phase 1 (§9: B7 is 6th); A1, A2a and A2b need no sibling and may be built any time after B10's units c1 and c2. Order: A1, A2a, A2b, A3, A4, A5. Every unit: `tools/check.py --full`, `HELIX_NO_ELEVATE=1`, never start the real app. Screenshots for the review come from the simulator tool with a fake session.

### A1. Messages and sentences (~85k tokens). Not subtle
Files: `messages.py`, `run_texts.py` (new), `route_tab.py` (texts move out), `session.py` (`"stop"` in `stop.json`, 2 lines). `"stop"` is also in B2b's F1, with a test of its own: if F1 is built first, this part of A1 is left out; if A1 is first, F1 keeps A1's code and test.
There is no History button before A2b. So the words "Press History" are one constant `DETAILS_STEP` in `run_texts.py`, and every sentence that sends him to the list is built with it ("... to see the details.", "... and send the text to Claude."). Until A2b it says `Open the Setup tab`; A2b changes the constant and its test. Tests first:
- `test_message_log_keeps_the_newest_2000`, `test_list_keeps_its_place_when_scrolled_up`, `test_list_accepts_no_typing`.
- `test_every_code_and_reason_has_a_sentence`: runs over all pairs of 2.7 plus all of `StopCause` once B6a is there; no digits-only code, no reason word with `_`, ends in a full stop. Fails today for 10, 15, 20 to 29.
- `test_stop_is_named_by_number` (stop.json with `"stop": 5` → "stop 5"; without → "its next stop"), `test_session_writes_the_stop_that_failed` (lap 0 and lap 1, last leg back to stop 1).
- `test_exit_5_names_the_first_error_line`, `test_codes_2_3_4_9_keep_their_sentence_and_send_to_the_list` (code 4 with both firmware texts too), `test_detail_of_a_stop_report_wins`.
- `test_no_board_error_name_reaches_the_status_line` (every `InputError` value in brackets in a `detail`; also `error <n>`, a `docs/` path and `stopped working: <text>.`; the list gets the whole text).
- `test_plain_walk_ended_by_another_player`, `test_no_way_names_both_stops`, `test_cancelled_and_not_started_read_as_one_sentence`, `test_ran_decides_between_ended_and_could_not_start`.
- `test_no_farm_sentence_names_a_command`: every text of B8 §2.1 and §2.2 through `farmSentence`; no `python`, no path.
Done: the tests of `endedText` pass with the new words; the old module names stay importable from `route_tab.py` until A2b.

### A2a. Messages in place, one flag for the minimap (~70k tokens). Not subtle
Needs A1. Two tabs stay. Files: `gui.py`, `route_tab.py`, `messages.py`. The five testing buttons and their code go (H136); `MessageList` stands in the Setup tab in the place of the console `Text`; `tell` and `note` replace `_printToGUIConsole`; the drain reads `minimap_lines`; `MapleGUI.minimap_seen` replaces `minimap_canvas is not None` in `_minimapFound`, `_minimapReady`, `_readinessInputs`. Tests first:
- `test_testing_buttons_are_gone` (H136).
- `test_minimap_lines_reach_the_list_and_the_idle_status_line` (idle and running; fails today: nothing reads the queue), `test_a_holder_without_the_queue_works`.
- `test_tell_during_a_run_leaves_the_status_line`, `test_a_long_map_error_shows_line_one_and_the_count`, `test_ready_follows_minimap_seen`.
Done: the app works as before with two tabs. ` (press History to see all <n> lines)` is built with `DETAILS_STEP` too (A1).

### A2b. One tab (~100k tokens). Subtle: focus, garbage collection, redraw
Needs A2a. Files: `gui.py`, `setup_rows.py`, `route_tab.py`, `live_minimap.py`, `minimap_lost.py`, `run_texts.py` (`DETAILS_STEP`), `tools/route_tab_sim.py`, `src/gui/CLAUDE.md`, root `CLAUDE.md` ("The window has two tabs"). Notebook, Setup canvas and its scroll frame go, the rows and the History switch come, the two draw buttons and "clear drawn nodes" work on `LiveMinimap` in its scale. Only "Only walk the route" works; "Farm" is not shown yet. Tests first:
- `test_the_window_has_no_notebook`, `test_rows_are_locked_during_a_run_and_stop_is_not`, `test_a_low_window_cuts_the_picture_and_not_the_list` (pack order of 2.1).
- `test_draw_buttons_mark_the_character_on_the_live_minimap`, `test_the_hints_beside_laps_and_minutes`.
- `test_history_replaces_saved_runs_and_opens_no_window` (count of `Toplevel` children stays 0).
- existing `tests/controller/test_route_tab.py`, `test_gui_startup.py`, `test_minimap_lost_gui.py`, `tests/route/test_route_tab_sim.py` changed only where they name the Notebook, the console or a text; `test_gui_notebook.py` is replaced.
Done: `python tools/route_tab_sim.py measure` on an idle PC gives key times not later than before the change (same command, both commits, same session). Hong's check on his PC: none needed; he sees it when he opens the app.

### A3. Farm start and live numbers (~105k tokens). Subtle: focus during Alt+Tab, start order
Needs A2b, `src/farm/session.py` (B2b's F4, which comes after B8's U1 and U2), `src/profile/` (B3) and `src/farm/plan.py` (B8's U1): the tab imports them, and basedpyright reports a module that does not exist. The tests put a stand-in in place of `make_farm_session`, which returns a fake session replaying a list of `RunEvent`s. Files: `route_tab.py`, `setup_rows.py`, `run_texts.py` ("Hands off"), `profiles.py`, `farm_panel.py` (numbers), `pyproject.toml` only if contract p is not there yet. Tests first:
- `test_farm_start_passes_the_settings` (unattended False, looked_at None, countdown 0 for auto and the field's value for manual, minutes of the field, `None` for an empty field, count_party).
- `test_hands_off_stands_from_the_click_on_start_to_the_end` (auto and manual, each state; the walk's texts stay), `test_starting_needs_the_starting_event`.
- `test_a_failed_build_is_said_and_no_worker_starts`.
- `test_focus_on_the_app_while_starting_does_not_stop_an_auto_run` (without the rule of 2.4: `stop("app_focus")` is called), `test_it_still_stops_a_running_farm_and_a_manual_start`, `test_focus_taken_between_may_walk_and_running_stops_the_run`, `test_a_pass_over_helix_that_ended_before_running_does_not_stop_it`.
- `test_arrow_keys_change_nothing_after_start` (key events sent to every field with `event_generate`).
- `test_newest_status_wins_and_none_shows_a_question_mark`, `test_old_news_turns_the_row_grey`, `test_a_wrong_payload_is_ignored`.
- `test_broken_profiles_stay_in_the_list`, `test_profile_of_another_class_is_not_listed`, `test_a_made_up_class_runs_through` (2.10).
- `test_farm_points_line_after_map_class_and_focus`, `test_missing_and_unusable_farm_points_have_their_own_sentence`, `test_recording_label_follows_the_kind`.
Done: a farm run of the stand-in session goes from Start to `Ended: The time limit was reached.` in the tests, with numbers above 0.

### A4. Needs-a-look panel and end sentences of the farm (~85k tokens). Subtle: evidence must not be lost
Needs A3 and B6a's `needs_look.py`. Files: `farm_panel.py`, `route_tab.py`, `run_texts.py`, `tools/route_tab_sim.py` (`measure` and `manual` pass a temporary `state_dir`), an automatic fixture for `tests/controller` and `tests/route/test_route_tab_sim.py` that sets `route_tab.STATE_DIR` to a temporary folder (2.5); a test asserts that the real folder is untouched. Tests first:
- `test_panel_shows_reason_look_and_picture`, `test_running_state_without_a_live_run_shows_the_second_form`, `test_unreadable_file_still_blocks`.
- `test_start_is_refused_until_the_button`, `test_a_file_that_appears_before_start_blocks`, `test_failed_clear_keeps_the_panel`, `test_missing_picture_is_said`.
- `test_nothing_but_the_button_clears` (source scan: one call of `clear_after_person_looked` in `src/gui`).
- `test_only_walk_is_blocked_too` (Start refused, panel visible with "Only walk" chosen, one click frees both kinds).
- `test_every_look_text_of_b6a_has_a_sentence` (every text of B6a §2.7, `clear (one picture could not be read)` too, and those that end with `; something lay over the game`), `test_the_panel_never_shows_a_reason_word` (over every code and reason of 2.7 with B6b's filled `detail`, with and without `stop.json`: no `(exit `, no word with `_`).
- `test_the_file_is_read_again_after_the_watchdog_and_after_the_click`, `test_a_damaged_file_says_so_in_plain_words`, `test_a_start_refused_for_the_note_says_look_first` (2.11).
Done: with a file for `unknown_window` in the temporary folder the panel shows, the button removes it, Start is free again.

### A5. The app's farm run in the simulator (~45k tokens). Not subtle
Needs A4 and B2b's F5 and F6. File: `tools/route_tab_sim.py`, new mode `farm [--end <reason>]`: it drives the tab with B2b's simulated session and a temporary `state_dir`, no board, no key.
The window the tool opened has the keyboard and no Alt+Tab takes it away, so with the rule of 2.4 (`app_has_keyboard` set when `running` is read) every run would stop as `app_focus`. So `farm` works without the focus rule, which has its own tests in A3: its session gets no `may_walk`, and before Start the tool calls `update_idletasks()` (so that no re-read is waiting), puts a function that does nothing in the place of `tab.rereadFocus` (the window's bindings and `startRun` look the name up each time) and clears `tab.app_has_keyboard`. `RouteTab` itself gets no switch for this.
Tests first: `test_farm_mode_ends_by_the_time_limit`, `test_farm_mode_runs_while_its_window_has_the_keyboard`, `test_farm_mode_with_an_unknown_window_shows_the_panel_and_the_button_frees_start`, `test_farm_mode_never_touches_the_real_state_dir`.
*As built:* the run is `SimFarm`'s, on its map `wild_boar_land`, at `--speed` times real time, and gets the window's own settings; `--end` is a script of `src/farm/sim/script.py`; `--pictures` saves what the window itself draws, never the screen; the window is shown without asking for the keyboard. One test (`tests/controller/test_farm_play.py`, slow) plays both ends in place of the four.
Done: `farm` ends with `Ended: The time limit was reached.` and numbers above 0; `farm --end unknown_window` shows the panel; screenshots of both for the review.

**In the game:** no agent presses this Start (H187; ruled, ADJ270-D1). M-app is the simulator run of A5: Start, no click, `Starting`, numbers that change, end by time limit, row and list right. The same `make_farm_session` runs in the game from the command line. The first farm start from the app in the game is Hong's own, whenever he likes; the phase report says "start from the app: shown in the simulator only" until then. §7 asks for a start "from the app or the command line", so the gate does not hang on it.

### E1. Profile editor (phase 2, ~110k tokens). Not subtle
Files: `profile_editor.py`, `setup_rows.py` (button). Tests first: `test_rows_follow_the_class_data` (Kanna and a made-up class without teleport), `test_what_was_saved_loads`, `test_refused_save_names_the_entry_and_keeps_the_file`, `test_kit_warning_does_not_block_saving`, `test_unsaved_changes_ask_on_close`, `test_start_is_refused_while_open`, `test_arrow_keys_are_not_offered`.

### E2. Farm-point editor (phase 2, ~140k tokens). Not subtle
Needs A3, B8's U2 (`validate_farm`) and B8's U3 (`score_plan`). With OUTLINE (H213): the safe spot snaps to the nearest outlined node, and `Start again from the map` and the line after a silent `restamp` read as in §2.9. Files: `farm_editor.py`, `setup_rows.py` (button). Tests first: `test_default_plan_for_a_new_map`, `test_stops_count_from_one`, `test_spawn_points_column`, `test_score_line`, `test_map_saved_again_is_restamped_by_itself` (the saved change: an orange node moved), `test_map_saved_with_another_minimap_size_is_not_taken_over` (the CSV's `# minimap_size` differs from the farm file's: farm file unchanged, `Farm points: not usable`, the line names both sizes), `test_start_again_keeps_unmoved_stops`, `test_moved_stop_cannot_be_kept`, `test_problems_select_their_stop`, `test_safe_spot_snaps_to_a_node`, `test_saving_with_problems_is_allowed_starting_is_not`.
**Split this into two units before phase 2 is built, each under ~110k.** The most natural cut: first the file and the table (load, `read_farm_file`, `default_plan`, `restamp`, `Start again from the map`, the stop table with "Monsters near", the score line, `Check` with its problem list, Save, the button in `setup_rows.py`; every test above but the safe spot), which keeps the portals and the safe spot of the file as they are; then the picture (the minimap at double size or the grey field, the numbered stops, portals and safe spot, placing them by a click; `test_safe_spot_snaps_to_a_node`).

## 5. Open facts
| # | Fact | How settled | Until then |
|---|---|---|---|
| B7-1 | Does Alt+Tab pass over the Helix window, and does Tk then report the keyboard? | M1/M2 session of B6b with the app open, game closed; reading `focus_get()` | the rule of 2.4 is right in both cases |
| B7-2 | Is the picture area high enough on Hong's captured/other monitor with rows and panel? | `winfo_screenheight()` at start is one line in the list; screenshot of A2b | picture area shrinks, Stop stays |
| B7-3 | Does the Helix window cover the game when both are on one monitor? | the start then ends as `unknown_window` with its sentence | the first-start mock-up says "on the other monitor" |
| B7-4 | How long the build of a farm session takes on Tk | A3 measures it; above 0.3 s it moves to the worker | on Tk |
| B7-5 | How long `starting` takes in the game | the times in the message list of the first farm runs | about 10 s expected (2.4); no limit in the tab |

## Proposed shared changes
1. **`stop.json` gets two optional keys, both written by `src/route/session.py`** (B2b; A1 may add the second): `"detail": str`, the `StopReport.detail` whenever a `StopReport` gives the end (also from `ready()`), and `"stop": int`, counted from 1, with reason `unreached`. §4.10 calls `detail` "the sentence for the user" but no place carries it to the app, because `ended` holds only `reason/source`. Nothing that reads `stop.json` today breaks: readers use single keys.
2. **`FarmSettings.count_party: bool = True`** as last field (B2b), handed to `Watcher` like `RunSettings.count_party` (H124, PD194-D1). Without it the checkbox has no effect in farm runs.
3. **`RunEvent("status", "Starting: ...")` at the start of `ready()`** (B2b), text as in 2.4. Without it the window says "Connecting to the board" while Alt+Tab goes through the windows. The tab goes by the word `Starting` at the beginning of the text and shows its own sentence (2.4), so B2b must keep that word. B2b's own text for `focus = "manual"`, where Helix brings nothing to the front: `Starting: Helix checks the game picture. Leave the mouse and the keyboard alone.`
4. **`RunEvent("ended")` is posted after `RunExtras.ended()` has returned** (B2b), so that the needs-a-look file is final when the app reads it.
5. **`make_farm_session(..., **session_args)`** must accept `sigint=False` from the app too, as the walk's session does; the comment in §4.11 names only `may_walk`.
6. `RunExtras.ready()` failure with a reason (`farm_file`, `died`, ...) and no trigger: exit code and reason as §4.10; the app calls it "Could not start" because no `running` event came. No change, stated for B2b.
7. **The `rune` event of B2b §2.2 shows no code word** (B2b): "Rune 3 not solved yet, 2 tries so far." instead of "Rune 3 not solved (<outcome>), 2 tries so far."; the outcome stays in `data`.
8. **Decisions file** (ADJ270 item 1): "H64 is amended for farm runs with automatic focus: until the run says `running`, a click is caught by the watch for a person instead (H184)." Undo: `focus = "manual"` in the profile, or one condition in `rereadFocus`.
9. **Root `CLAUDE.md`, Safety rules, the bullet on H169** still lets an agent "press Start in the app" in the game. H187 is newer and forbids it: "an agent may run the farm or walk command line against the board ...; it never presses the app's Start in the game (H187)." The bullet "A walk starts only from ..." names the same exception.
