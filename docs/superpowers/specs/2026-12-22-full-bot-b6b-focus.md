# DES-B6b: a person at the PC, the game in front, the checks of a start, the end of a run

Status: design, 2026-12-22, with fix rounds 1 (DES-B6R, ADJ270) and 2 (DES-B6R2). Reader: the agents that build it. Code facts are p2-bot by symbol name. "Design" = `docs/superpowers/specs/2026-12-22-full-bot-system-design.md`; "B6a" = `2026-12-22-full-bot-b6a-safety.md`, whose part 1.3 is the ground this file stands on. `[own]` = a name that is not in the design's §4.11. [first value] = nobody has measured it. *run* = tried on this PC on 2026-12-22 (`scripts/des-b6b/`, gitignored, main checkout; nothing there sends input or keeps a key).

## 1. Scope, inputs, gives and takes

### 1.1 Scope
In: `HumanInputWatch`, `idle_seconds`, `FocusKeeper` (§5 of the design), `refuse_start`, `StartParts`, `run_start_checks` (§3.1, step 11), `close_run`, the tool for M1 and the first part of M2, the title-bar check of M2's second part, the checklist of §6 with its command.
Out: causes, monitor, rules, `unsure`, the files (B6a); the reader of `title_active`, `anchor_ok`, overlays (B1b); who calls `ready()`, `prepare()`, `ended()` and repeats `release_all` meanwhile (B2b); the plan of Alt+Tab key steps (B4).

### 1.2 Files
| File | Content | May import of ours |
|---|---|---|
| `src/farm/human_input.py` | `HumanInputWatch`, `idle_seconds`, `[own]` `is_board`, `RawSource`, `RawEvent`, `WindowsRawSource` | `src.farm.safety`, `src.input.protocol` (`BOARD_PNP`) |
| `src/farm/focus.py` | `FocusKeeper` | `src.farm.safety`, `src.input`, `src.screen` types, `src.route.ports` |
| `src/farm/start.py` | `refuse_start`, `StartParts`, `run_start_checks`, `close_run`, `FinalLook` (re-export), `[own]` `proofs_done`, `proof_sum`, `write_proof`, `forget_proof` | `safety`, `needs_look`, `run_end`, `focus`, `human_input`, `plan`, `src.classes.moves`, `src.route.leg_check` |
| `src/farm/measure/focus_check.py` | M1 and M2: `windows`, `pass`, `title`, `link-loss` | those above, `src.route.runtime`, `src.input.harness.soak` (imported only by `windows` and `pass`, after the arguments are read), `src.farm.measure.false_alarms` (`load_old`, imported only by `title`) |
| `src/farm/measure/preflight.py` | the machine's half of the checklist | `needs_look`, `start`, `human_input`, `src.farm.measure.false_alarms` (`reader_sum`), `src.route.runtime` |
| `docs/superpowers/in-game-session.md` | the checklist, text of 2.8 | |

### 1.3 Gives
Everything in §4.11's block "Safety, start and end" that names these files, with B6a's `now_ns`. Exact behaviour and additions:

```python
# human_input.py
class HumanInputWatch:
    def __init__(self, safety: SafetyMonitor, *, source: Callable[[], RawSource] = WindowsRawSource, log: Callable[[str, bool], None] | None = None) -> None    # source: [own], tests only. log: the session's log, RunParts.log, (text, error): it gets Windows' error number and a program's error text, which no sentence for the user carries; None = the module's logger
    def start(self) -> Result[None, str]    # route-run, step 9 of §3.1, after the board has connected. Blocks at most 5 s, normally under 0.1 s. A Failure has already called safety.hold(WATCH_DEAD, text): the caller need do nothing with it
    def board_events(self) -> int           # [own] any thread; how many key events of the board this watch has heard since start(). A count only: no key, no time
    def stop(self) -> None                  # any thread but human-input; may be called twice and without start; at most 2 s
def idle_seconds() -> float | None          # any thread; 0.0 and up, 1 ms steps, wraps right after 49.7 days; None = Windows gave no answer
def is_board(device_name: str) -> bool      # [own] pure
# start.py
IDLE_NEEDED_S = 600.0; LOOK_MAX_AGE_S = 300.0; SEE_S = 5.0; WATCHES_S = 5.0; PLAYER_LOOK_S = 2.0
def refuse_start(*, unattended: bool, looked_at: float | None, state_dir: Path = STATE_DIR, idle: Callable[[], float | None] = idle_seconds) -> Result[None, str]     # idle: proposed change 1
@dataclass(frozen=True)
class StartParts: ...                       # the fields of §4.11 plus idle_seconds: Callable[[], float | None] = idle_seconds; needs_mp: bool = True     (change 1)
def proofs_done(state_dir: Path = STATE_DIR) -> Result[None, str]           # [own] all five parts are there and say passed, and title, person and link_loss were made with the code that is starting (their sum); the Failure names each part that does not, and its command
Part = Literal["windows", "person", "pass", "title", "link_loss"]       # m1.json: windows, person · m2.json: pass, title · link_loss.json: link_loss
def proof_sum(part: Part) -> str | None         # [own] which code the part rests on, as one sha256; None = the part rests on no code of ours. See "The sum"
def write_proof(name: Literal["m1", "m2", "link_loss"], part: Part, facts: Mapping[str, object], state_dir: Path, *, made_with: str | None) -> Result[None, str]     # [own] adds one part, keeps the others; a part that is not of this file, or title, person or link_loss with made_with None → Failure. Only focus_check.py, and test fixtures. state_dir and made_with have NO default: a forgotten argument would write a real proof, or one without its sum
def forget_proof(part: Part, state_dir: Path) -> Result[None, str]          # [own] takes one part out, keeps the others; nothing there → Success. Only focus_check.py
# focus.py
class FocusKeeper:
    def __init__(self, layer: InputLayer, hud: HudWatch, rules: WatchRules, positions: PositionSource, stopped: Callable[[], bool], *, board_events: Callable[[], int], clock: Clock | None = None, log: Callable[[str, bool], None] | None = None) -> None     # board_events: change 7, no default, because a forgotten argument would switch the check off. clock: change 2; None = the real one. log: as HumanInputWatch's; it gets the board's error name; None = the module's logger, for focus_check
    def bring_to_front(self, mode: Literal["auto", "manual"]) -> Result[None, str]      # route-run, once per run; the Failure text is the sentence for the user; DEAF is the one text that step e must know
DEAF = "The watch for a person at the PC did not hear the board's own keys while the game was in front, so it would not hear a person either."     # [own]
```

**The proof files.** Each is a JSON object with one entry per part: `{"passed": true, "at": "<UTC>", "facts": {...}, "sum": "<proof_sum, or null>"}`, written like B6a's `needs_look.json` (temporary file, `fsync`, `os.replace` with its retries). A damaged file counts as missing: `proofs_done` refuses, `write_proof` starts a new one with its own part only, `forget_proof` deletes it. `proofs_done` wants all five parts with `passed` being `true`, and for `title`, `person` and `link_loss` a `sum` equal to `proof_sum(part)` of the code that is starting; `windows` and `pass` rest on no code of ours and have none (the table below).
*Two commands at once* (`title` may run at any time, also beside `pass`, and both use `m2.json`): `write_proof` and `forget_proof` hold a lock while they read and write, `msvcrt.locking(fd, LK_LOCK, 1)` on `<state_dir>/proofs.lock`. Without it `title` could write back the old `pass` that `pass` has just deleted. Windows lets go of the lock when the process ends, so a killed command blocks nobody; not got within its 10 s → `Failure`. *Run* (`scripts/des-b6f2/lock.py`): two threads, then two processes, 200 writes each into one file: nothing lost with the lock, 60 to 90 % of the writes failed or lost without it.

**The sum: which code a proof was made with.** The proofs lie in one folder for all checkouts and worktrees, so a start with another title-bar reader or another watch would find a proof that says nothing about it. `proof_sum(part)` = sha256 over the files the part rests on, in the order of their paths relative to the checkout (with `/`), each as path, then content with `\r\n` replaced by `\n` (as B8's `csv_sha256`; git here writes CRLF, an agent's editor LF), without `__pycache__` and `*.md`. The checkout is the one the running code lies in (`parents[2]` of `start.py`), not `STATE_DIR`'s.

| Part | Files |
|---|---|
| `title` | all of `src/screen/**` and `assets/hud/**`: the files of B6a 2.9, point 5, without `safety.py` and `run_end.py` |
| `person` | `src/farm/human_input.py` (ruled, DES-B6R2-D1: H169's stop at the first touch rests on it) |
| `link_loss` | the file that holds `lift_after_link_loss`, the repair of B4 2.7a, and nothing else (B6b-4a-D2 = B; its name stands in `_PROOFS` of `start.py`): since B4-U8 this proof says that our own repair lifts the held keys, so another repair needs a new probe |
| `windows`, `pass` | none, `None`: each start proves the focus again by picture and movement, and a board taken for a person ends the run at once |

Any change of these files counts, a comment too. The command takes the sum directly after `forget_proof` and not at its end, because a file may be edited while the test runs. A file that cannot be read (`OSError`): `proofs_done` refuses as if the code had changed, `focus_check` ends with 1.

**For B2b.**
- `prepare()`: `refuse_start(unattended=..., looked_at=..., state_dir=..., idle=...)` first, `mark_running` last. Its `Failure` is exit 5.
- `before_countdown()`: `human.start()`; the result needs no handling (above).
- `attach()` or wherever the keeper is made: `HumanInputWatch(safety, log=parts.log)` and `FocusKeeper(..., board_events=human.board_events, clock=..., log=parts.log)`. A stand-in for `HumanInputWatch` has `board_events()` too; the simulator's counts the steps its link plays.
- `ended()`: `close_run(..., hud=None)` is allowed for a run that ended before there was a `HudWatch`.
- `ready()`: `run_start_checks(StartParts(...))`. `StartParts.stopped` = "`on_stop()` was called", the same flag its release guard uses. `needs_mp` = the profile has a key for an MP potion. `idle_seconds` = `FarmParts.idle_seconds` or the real one.
- The simulator needs no stand-in for `FocusKeeper`: a simulated HUD whose `title_active` is True from the start makes the real one send no Alt+Tab, only the proof (Right and Left), which `SimLink` can play. With a stand-in, `bring_to_front(mode)` must call `rules.focus_pass(False)`, or `FOCUS_LOST` is never tested. `SimLink` raises `UnknownMove` on Alt+Tab (B4), on purpose. `state_dir` of an unattended run in a test needs all five parts: the test's fixture calls `write_proof(name, part, {}, state_dir, made_with=proof_sum(part))` once per part. The simulator's own code never does (test: `write_proof(` stands in `src/` and `tools/` only in `start.py` and `measure/focus_check.py`).

**For B7 (texts and one behaviour).** In every farm run, also one started in the app, any touch of mouse or keyboard after step c ends the run with 23. So from the click on Start on, the tab says: "Take your hands off the mouse and keyboard. Any touch stops the bot." With `focus = "manual"` the click into the game must happen in the countdown.

### 1.4 Takes
`SafetyMonitor` (`beat`, `report`, `hold`, `arm`, `all_reported`, `first_beat_ns`), `WatchRules.focus_pass`, `blind`, `unsure`, `restart_rule`, `take_final_look`, `play_end_sound`, the file functions (B6a), `can_start`, `stop_asked` (B6a); `HudWatch.latest`, `wait_newer` (B1a); `InputLayer.switch_window`, `walk`, `BOARD_PNP` (B4); `load_farm_file`, `validate_farm`, `FarmPlan.minimap_size` (B8); `unsourced`, `numbers_used` (B10); `RunParts` (B2b; today in `session.py`); `StopReport`.

## 2. Design

### 2.1 Telling a person from the board: raw input
Windows' raw input names the device of each event and delivers it also when another window is in front. Sources: `RIDEV_INPUTSINK`: "enables the caller to receive the input even when the caller is not in the foreground. Note that hwndTarget must be specified" (learn.microsoft.com, `RAWINPUTDEVICE`); "Only one window per raw input device class may be registered to receive raw input within a process" (`RegisterRawInputDevices`); "hDevice can be zero if an input is received from a precision touchpad" (`RAWINPUTHEADER`).

*Run* (`raw_probe.py`): a window of the ready-made class `Static` with the parent `HWND_MESSAGE` (-3) registers for keyboard, mouse and media keys with the flags `RIDEV_INPUTSINK | RIDEV_DEVNOTIFY` (0x100 | 0x2000) in 12 to 26 ms. It is never visible and never takes the focus. Straight after the registration Windows sends one `WM_INPUT_DEVICE_CHANGE` (0xFE, `wParam` 1) per device that is there: 9 on this PC, among them both parts of the board:
`\\?\HID#{00001812-0000-1000-8000-00805f9b34fb}_Dev_VID&0205ac_PID&820a_REV&0210_1020ba4e2771&Col01#...` (keyboard) and `...&Col02#...` (media keys). `PostThreadMessageW(WM_QUIT)` ended the thread, `RIDEV_REMOVE` and `DestroyWindow` worked. Structure sizes on 64 bit: header 24, `RAWINPUTDEVICE` 16. No event came while nobody touched anything (9 s).

**What is watched:** page/usage 1/6 keyboard, 1/2 mouse (touchpads arrive as one), 12/1 media keys. Not game pads: some report without being touched, and `idle_seconds` does not see them either.
**What counts as a person:** every event from a device that is not the board, with one exception, F12. No threshold for a small mouse movement: an unattended start needs 10 minutes without a single input, so a mouse that twitches by itself is found there and never in a run. Also counts: handle 0, a device whose name cannot be read, input made by software (remote control programs, other agents' tools).
**The board:** `is_board(name)`: the name, in lower case, contains the BLE keyboard service `{00001812-0000-1000-8000-00805f9b34fb}` and `_vid&0102e5_pid&0000_` (built from `BOARD_PNP`). B4 prefers the Bluetooth address; here the identity is used, because `HumanInputWatch(safety)` gets no address, and it gives nothing away: a second board with our firmware is no person either. Before the new pairing (B4) the old numbers stand in the name, so the watch refuses the start instead of taking the board's own keys for a person.
**F12** belongs to the stop control, whose hook swallows it; whether raw input sees a swallowed key is not documented for certain, so both cases must work: for a keyboard event the watch reads `VKey` (offset 6 of `RAWKEYBOARD`) into a local variable, compares it with 0x7B and drops the event. **This is the only place where a key code is read. It is never stored, logged, returned or put in an exception text** (a record of keys would be a key log, root `CLAUDE.md`). For mouse and media keys only the header is read (`RID_HEADER`).

```python
@dataclass(frozen=True)
class RawEvent: kind: Literal["input", "arrival", "removal"]; device: int; what: Literal["mouse", "keyboard", "media"] | None = None; f12: bool = False
class RawSource(Protocol):                      # open, next, name, close: only on human-input (a window and its registration belong to the thread that made them)
    def open(self) -> None                      # OSError with the Windows error number
    def next(self, timeout_s: float) -> list[RawEvent] | None       # waits for a message, drains the queue; None = woken to end
    def name(self, device: int) -> str | None
    def close(self) -> None                     # RIDEV_REMOVE, DestroyWindow
    def wake(self) -> None                      # any thread: PostThreadMessageW(WM_QUIT)
```
`WindowsRawSource.next`: `MsgWaitForMultipleObjectsEx(0, NULL, ms, QS_ALLINPUT = 0x04FF, MWMO_INPUTAVAILABLE)`, then `PeekMessageW(PM_REMOVE)` up to the first input or until empty (a moving mouse can fill the queue faster than it is emptied, and nobody would hear of it before the mouse rests; the flag makes the next wait return at once when messages are left), each message also to `DispatchMessageW`, so Windows can free the input data. No window procedure in Python: the messages are read from the queue, and `Static` has its own.

**Thread `human-input`** (daemon):
```
open(); ready event
loop: events = source.next(0.25)                    # None → close, end; None without `stop` → an exception, so WATCH_DEAD
      safety.beat("human-input") at most every 0.2 s and at least every 0.25 s + one batch
      arrival → names[device] = name(device) or ""; is_board(names[device]) → board_seen.set();  removal → names.pop(device)     # Windows may give a handle out again
      board off Windows' list = a removal of a name that passes is_board, and no other handle has that same name (else the board is back already under a new number); it ends when the board's name comes again
      input: n = names.get(device), else look it up now.  is_board(n) and what == "keyboard" → _board_events += 1, F12 or not.  n is empty, the board is off Windows' list, and what is "keyboard" or "media" → nobody's (the board's last keys: Windows says "removed" before it hands them over; the run ends by the link).  f12 → skip.  not is_board(n) → safety.report(HUMAN_INPUT, sentence)
any exception → safety.hold(WATCH_DEAD, "The watch for a person at the PC stopped working."); then log(f"{type(exc).__name__}: {exc}", True) in a suppress(Exception); close; end
```
- `_board_events` is a plain number that only this thread changes. It shows that the watch hears: its silence alone would look the same for "nobody is there" and for "raw input does not arrive". With the game in front only the board can show it, because no software input is made while the game is open (H169).
- `arm()` forgets reports from before; a mouse in motion is reported again within milliseconds, so it still ends the run.
- From the touch to `RunSession.stop` there is one thread switch: under 20 ms expected, bound 0.2 s (phase 1 gate) up to "all keys up on the board", measured in M1.
- A mouse with 1000 events a second: about 20 µs each in Python, 2 % of one core, and only until the run has ended.

**`start()`**, once per watch: a second `start` is refused (`hold(WATCH_DEAD)`, `Failure`), because the events of the first are spent. (1) start the thread, wait up to 2 s for `open`; (2) wait up to 3 s for the event `board_seen`, which human-input sets when a name passes `is_board` (route-run never walks through `names` itself: Python raises when a dict changes size meanwhile): `BleLink.connect` may return before Windows has listed the keyboard. A failure of either: stop the thread, `safety.hold(WATCH_DEAD, text)`, return `Failure(text)`. Here too, as in the thread, the hold comes before any `log` call and `log` is called in a `suppress(Exception)`: a log that raises, or waits, must not lose the hold (stop first, log second). Texts: `Windows did not let Helix watch the mouse and keyboard.` (Windows' error number goes to `log`); `Windows does not list the Helix board as a keyboard under its own name. Pair it again.`

**`idle_seconds()`**: `GetLastInputInfo` and `GetTickCount`, `((now - dwTime) & 0xFFFFFFFF) / 1000` (*run*: 32.0, six seconds later 38.03). The board's keys reset it. **Consequence:** the next unattended start is possible 10 minutes after the last key of the run before. Nothing shortens that: between two runs nobody of ours watches for a person, and this figure cannot tell whose key it was.

| `HUMAN_INPUT` | Sentence |
|---|---|
| watch | `Someone used the <mouse / keyboard / volume or media keys> of this PC.` |
| watch, no device name | `Something that is not the Helix board gave input to this PC.` |
| step d | `The PC was used <n> s ago. A start with nobody at the PC needs 10 minutes without mouse or keyboard.` |
| step d, `None` | `Helix cannot tell how long the PC has been idle.` |

### 2.2 `FocusKeeper`: one pass, then the proof
Runs on `route-run` inside `ready()`. It never asks Windows anything; "in front" means only: checks 1 and 2 hold in the picture and the character obeys.

**The two checks:** `in_front(state)` = `anchor_ok and title_active is True`. `_checks(after_ns, limit_s)` walks through `hud.wait_newer`, in slices of at most 0.05 s so that `stopped()` is asked between them:
two states in a row with `in_front` → True; two in a row with `not anchor_ok` or `title_active is False` → False at once; a title bar that cannot be read counts for neither and breaks both rows; the limit → False.

```
bring_to_front(mode):
    t0 = now
    if not _checks(now - 1.0 s, CHECK_S):
        if mode == "manual":  return Failure("The game is not the active window. Click the game during the countdown.")
        why = blind(hud.latest(), now, overlay_age_s=UNKNOWN_WINDOW_S)          # §5, condition 1: uncovered, alive, nothing unknown over it
        if why: return Failure(f"Helix did not look for the game, because {why}.")             # why: a sentence part of B6a 2.4
        rules.focus_pass(True)                                                 # directly before the first Alt+Tab
        for n in 1..MAX_TABS:
            if stopped(): return Failure("stopped")
            if now - t0 >= PASS_S: break
            done = layer.switch_window(n)                                       # no stimulus, so no reaction wait in front of it
            if Failure: log the error; return Failure("The board did not confirm Alt+Tab, so nobody knows which window is in front.")
            _wait(SWITCH_PAUSE_S from done_ns)
            if _checks(now, CHECK_S): break and go on
        else / after the time: return Failure("The game did not come to the front in <n> tries.")
    rules.focus_pass(False)                                                    # every path, manual too, directly before the proof
    return _proof()
```
- **After a `Failure` of `switch_window` the pass ends.** With `ABORTED`, `NOTIFY_FAILED`, `ACK_TIMEOUT`, `LINK_LOST` nobody knows whether the switch took place (B4), so the count n, which relies on the order of the windows, is worth nothing. No key follows. The picture decides afterwards: the final look says what lies there.
- No sentence for the user carries a board error name or a Windows error number (H151): both go to `log`, as `log(text, True)`. What he can do is the app's text for the reason (B6a 2.1, B7 2.7).
- A `Failure` leaves the rules in the pass: the run is ending, and a wrong window over the game must not turn `no_focus` into `unknown_window`.
- `_wait` sleeps in slices of 0.05 s and asks `stopped()`; True → the caller returns `Failure("stopped")`.
- *Time:* the schedules of n = 1 to 7 together take about 5.6 s in the median (B4), plus 7 pauses of 0.5 s, plus 7 x 0.4 to 1.2 s of looking: 12 to 18 s. The 20 s are asked before each try; a try that has begun is finished, so this part ends after about 23 s at the latest. The proof has its own limit, `PROOF_S`, asked directly before each key, after the wait for a clear picture (up to 5 s); without it readings that flicker could stretch it to about 70 s. The one key that may begin later is the UP that follows a DOWN which moved her.
- *Early end "two tries changed nothing on either monitor" (§5, point 3): left out* (change 3). It needs a second screen capture, and it is wrong whenever two neighbouring windows in the order look alike or are hidden; what it saves is at most 5 presses of Alt+Tab that by its own test do nothing.

**The proof.** All taps are `layer.walk(key, TAP_MS)`: a schedule of its own, which returns after the board has reported all keys up. Not `layer.tap`: its hold is 116 ms on average, 1.5 px on the minimap, which cannot be told from the 1 px the dot jitters. *Run* with the real timing model, 20,000 draws: at 240 ms the way is 1.7 to 5.8 px, 3.2 px in the median at 12.5 px/s (H81), and below 2 px in 4 of 100 taps; at 200 ms in 14 of 100. Windows repeats a held key after 250 ms at the earliest, so in a wrong window a tap is nearly always one press of an arrow.
```
_proof():
    t1 = now
    _still(STILL_S) or Failure("The character did not stand still.")            # all readings within 1 px for 1.0 s; limit 5 s
    n0 = board_events()                                                         # from here on only the game has the keyboard; the Alt+Tabs before went through other windows
    before = None
    for i in 0..MAX_TAPS-1:
        moved = _tap(RIGHT if i even else LEFT, until=t1 + PROOF_S)             # a Failure goes out at once
        if moved and before: return _heard(n0)                                  # two in a row, in opposite directions, each the way it should go
        if i == 1 and not moved and not before and _rope_obeys(): return _heard(n0)     # she may hang on a rope; if not, the taps go on
        before = moved;  _still(0.3)                                            # its limit passing is not a failure here
    return Failure("The game looks active, but the character does not obey the arrow keys.")
_heard(n0): wait up to HEAR_S until board_events() > n0 → Success; else Failure(DEAF)       # no key goes out in it; asks stopped() like every wait
_tap(key, until):
    _sure()                                                                     # until a state with t_ns after this call has unsure(state, now) None; at most 5 s → Failure(f"Helix pressed no arrow key, because {why}.")
    if until is not None and now >= until: return Failure("The character did not obey the arrow keys within 20 s.")
    x0 = newest reading;  layer.walk(key, TAP_MS);  Failure → log the error; Failure("The board did not play an arrow key.")
    True when a reading up to TAP_LOOK_S after done_ns lies >= MOVED_PX the way of the key
_rope_obeys(): DOWN moves her down by >= MOVED_PX, and then UP moves her up by as much → True. UP goes out only after DOWN has moved her, and then in any case (until=None). PROOF_S over at the moment DOWN would go out (after its _sure()): no tap, False
```
- Six taps instead of two: a wall on the right, a knock-back or one short tap would otherwise block all unattended runs. With 4 of 100 taps too short, a wrong "does not obey" comes in 1 of 4000 starts, with a wall on her right in 1 of 200 (*run*: `proof_sim.py`, which also shows that n = 1, 2, ... reaches the k-th of up to 8 windows at n = k - 1, if Windows keeps the order of last use). Two knock-backs in a row, each within 0.5 s of a tap and in its direction, would be a false proof; one alone never is.
- **The watch must hear the board (ADJ270 item 3).** The arrow taps of the proof come through the same raw input as a person's keys would. When none of them was heard, the game or its protection keeps raw input from us, and nobody could stop the run by touching the PC. So the start ends with 29 before any farm key, attended or not.
- Up is the key that walks into a portal. She hangs on a rope when it goes out; the first farm action is a move from wherever she stands (`P9` of B2a: casts, potions and runes wait for the first move that worked).
- `positions.read()` hands out each picture once (`STALE` else); the loop reads every 0.02 s. A failed reading counts for nothing. The walker starts with its own reading afterwards.
- While the proof runs all rules are on: a title bar that turns inactive for 0.6 s ends the start as `focus_lost`, a window that stayed over the game as `unknown_window` after 1.0 s. `_still(1.0)` comes first and `unsure` holds from 0.4 s, so no tap goes out into a picture with such a window.
- Before `Success` only the six keys Alt, Tab, Left, Right, Up, Down may go out; a test reads every step sent.

### 2.3 `refuse_start` (step 3, inside `prepare()`)
First that applies:
1. `read_needs_look()` is not `None` → `The last run's end has not been looked at: <detail or reason>. Picture: <path>.` This is asked of every start; the app has called `clear_after_person_looked()` before it calls `run()`. The state "running" → `The last run was cut off (crash, killed or power cut) and has not been looked at.`
2. Not unattended → `Success`.
3. `proofs_done()` fails → `Not proven on this PC yet: <each part that is missing or was made with other code>. See docs/superpowers/in-game-session.md.` Three small files in `STATE_DIR` with five parts; the text names each missing one with its command:

   | File | Part | Words in the text | Command of `focus_check` |
   |---|---|---|---|
   | `m1.json` | `windows` | the order of the windows with Alt+Tab, and that the board is not taken for a person | `windows` |
   | | `person` | that a person's touch stops the keys | `windows --person` |
   | `m2.json` | `pass` | bringing the game to the front | `pass` |
   | | `title` | telling the game's active title bar from its inactive one | `title` |
   | `link_loss.json` | `link_loss` | that a run lifts its held keys after the Bluetooth link broke | `link-loss`, started before the probe `link_loss_hold` |

   A part whose sum differs (1.3) is named as `<words> (the code has changed since)`, with the same command. For `person` this text follows, because only Hong can repeat it; it is written for him, and the agent passes it on as it stands:
   > `The part of Helix that notices when somebody uses this PC has been changed since you tested it. Until you have tested it again, the bot does not start with nobody at the PC. It takes half a minute, with MapleStory closed: close the game, tell the agent, and come to the PC. A test window tells you when to move the mouse, press a letter, press a volume key and press F12. The agent starts the test with: python -m src.farm.measure.focus_check windows --person`

   `m1.json` and `m2.json` are §5, condition 4, in code. `link_loss.json` is the condition of the board review (`notes/DES-B4R.md`, B4-R5): in none of the 20 faults of the last two fault soaks was a key down when the link went, so nobody knows whether Windows lifts it. If it does not, she walks or attacks without limit with nobody at the PC, and no part of the bot can stop her, because `LINK_LOST` has ended the run and nothing connects again. The refusal holds for every unattended start, measurements too, before the first key.
4. `idle()` is `None` or below `IDLE_NEEDED_S` → sentence of step d.
5. `looked_at` missing, older than `LOOK_MAX_AGE_S`, or more than 5 s in the future → `Look at both monitors first and give the time of that look (--looked-at). The last one is <n> s old.`

### 2.4 `run_start_checks` (step 11)
Every loop and every step begins with `if p.stopped(): return Failure(StopReport(0, "cancelled", ""))`; the session then uses the trigger, not this report (B6a R6). Times by `p.run.clock`.

| Step | Work | `Failure` |
|---|---|---|
| a1 | `load_farm_file(p.farm_file, p.run.node_map, p.class_key)` | `StopReport(5, "farm_file", text)` |
| a2 | `plan.minimap_size` against the shape of the newest minimap picture (`p.run.shared`, under its lock); not equal → `This farm file is for a <w>x<h> minimap, the game shows <w>x<h>.` | the same |
| a3 | `validate_farm(plan, p.run.rg, p.run.ropes, p.kit)`: all problems, one per line | the same |
| a4 | only `p.unattended and not p.measuring`: `set(unsourced(p.moves)) & numbers_used(p.run.rg, stops)` not empty → `<number> of <class> has not been measured. Write its value and where it comes from into the profile; python -m src.route.harness.measure_moves --supervised --class <key> measures most of them` | `StopReport(5, "not_measured", text)` |
| a5 | only `p.unattended`, measurements too (H240): the map is larger than the game's picture (`minimap_size * game_px_per_minimap_px` against 1366x768), so the camera scrolls; or the farm file does not give that scale. The text says what to do. This row goes when H240 is lifted | `StopReport(5, "camera_scrolls", text)` |
| b | below | 28, 20 or 21; 29 when the watch for the picture is dead |
| c | wait until `all_reported()` and `now - first_beat_ns("watch") >= PLAYER_LOOK_S`, at most `WATCHES_S + PLAYER_LOOK_S` (after `WATCHES_S` it waits only for the 2 s of a player watch that answered late: without them a key could go out before `Presence` can be sure of a player); then `r = p.safety.arm()` in every case (it names a silent watch itself); `r` not `None` → that | 29, 15, 20, 21, 28 |
| d | only `p.unattended`: `p.idle_seconds()` | `StopCause.HUMAN_INPUT.report(sentence)` |
| e | `p.focus.bring_to_front(p.focus_mode)`; its text | `DEAF` → `StopCause.WATCH_DEAD.report(text)`; every other text → `StopCause.NO_FOCUS.report(text)`. For attended starts too: the app relies on the watch from step c on (H184) |

Order inside a: from the file alone to what needs the picture; a wrong map stops at a1, because the hash and the stops do not fit.
**Step b.** `first` = `t_ns` of the first state seen. Until `SEE_S` have passed, for each newer state: `good` = `can_start(s, now, p.needs_mp) is None` (B6a 2.4: not `blind` with `UNKNOWN_WINDOW_S`, EXP read, MP read when `needs_mp`); passed when the newest state is good **and** `s.t_ns - first >= UNKNOWN_WINDOW_S`, so a window that is already there has had its second. Two states in a row with `dead is True` end it at once. At the limit the newest state decides: `dead is True` → `DIED`; not `anchor_ok` or an unknown overlay of that age → `UNKNOWN_WINDOW`; else, or no state at all → `HUD_UNREADABLE` with the names of what is missing. When no fresh state came, `arm()` is asked first (and disarmed again): if it answers `WATCH_DEAD`, a watch that did not start or broke, that is the end, with the watch's own sentence. Passed: one log line when `s.level` differs from `p.kit.level`.
- `needs_mp`: a class without MP has `mp = None` for ever (H198); without a potion key nothing uses MP.
- A person who touches the mouse in steps a or b is not lost in an unattended start: `report` before `arm()` is forgotten, but step d finds it in the idle time. After `arm()` the watch ends the run. Between them there is no gap: d reads after c.
- Nothing between d and the first key waits longer than one look at the picture (up to 1.2 s); the watch is armed during it.

### 2.5 `close_run`
Steps and order are fixed in B6a 1.3. Form:
```python
def close_run(code, reason, trigger_source, *, detail, reached_ready, hud: HudWatch | None, run_folder, state_dir=STATE_DIR, now_ns=time.perf_counter_ns) -> FinalLook | None:
    look, mine, sound = None, True, False
    try:
        if reached_ready:
            look = take_final_look(hud, run_folder, now_ns=now_ns) if hud is not None else FinalLook(False, 0, "not clear: no fresh picture", None)
        asked = stop_asked(state_dir)                                    # after the look, whatever ended the run: an agent's stop that came second is in no source (B6a 2.6)
        if not asked and restart_rule(code, reason, trigger_source, look) == "may_restart":
            wrote = remove_needs_look(run_folder, state_dir)             # Failure → one log line; the file blocks the next start
        else:
            words = detail or ("An agent asked for the stop." if asked else _words(code, reason))
            wrote = complete_needs_look(run_folder, code, reason, words, look.text if look else "", look.picture if look else None, state_dir)      # Failure → one log line
            sound = True
        mine = is_successful(wrote) or wrote.failure() != OTHER_RUN      # the note, and so perhaps the stop file, is of a run started meanwhile
    except Exception: log.exception("the end of the run could not be written")     # the file stays as it is and blocks
    finally:
        if mine: remove_stop_file(state_dir)                             # directly after the note: later it could be the stop file of a run started meanwhile. Returns a Result, never raises
    if sound: play_end_sound()                                           # last: it takes up to 3 s
    return look
```
`_words`: for an end the session named by itself (`detail == ""`): `The run ended with <reason> (exit <code>).`; reason `None` → `The run crashed or ended without a reason (exit <code>).` Not `BaseException`: `run_cleanup` holds a `KeyboardInterrupt` and goes on.

### 2.6 Alarms while the start is running
B6a settles every pair (R1 to R6). What is special between `arm()` and the first move:

| Something happens | Then |
|---|---|
| A person touches the mouse while Alt is held down | `stop` → `release_all` lifts Alt; Windows brings the marked window to the front. `switch_window` returns `ABORTED`, no further key; exit 23. The person finds another window in front than before: accepted |
| Any stop in the 0.05 s between `stopped()` and the send | `FarmExtras` repeats `release_all` every 50 ms until `ready()` has returned (B6a, change 2), so at most one press of 50 ms |
| A window opens over the game during the pass | The rules rest; checks 1 and 2 do not hold for it, so it costs a try. Still there at the end: `unknown_window` after 1.0 s, or `no_focus`. Both need a look |
| She dies, or a player comes during the pass | Their rules are on: 20 or 15 |
| The proof worked, but the watch heard no key of the board | 29 before any farm key; needs a look. The same at every further start: then it goes to the orchestrator, because H169 cannot be kept that way |
| The board is gone | `switch_window` or `walk` fails: 24 with the sentence of 2.2; the board's error name is only in the log. Needs a look, because a window may be up |
| F12 | 0, `stopped` |

### 2.7 M1 and M2: `python -m src.farm.measure.focus_check windows | pass | title | link-loss`
`windows` and `pass` send keys. Before any listener, link or key they ask `soak.maple_check()` once (H60, H66: an agent answers `y` only when Hong has said it in the same session) and go on only on its `True`; no name in `soak` is moved or changed. They need the board after B4's new pairing and an idle PC, except for the person's part. They put a result file beside the run folder and call `write_proof` only when everything passed.
**Order in every subcommand:** read the arguments (wrong → exit 2, nothing changed) → `forget_proof(part, STATE_DIR)`, before the question and before anything else is read; it cannot be deleted → exit 1 → `made_with = proof_sum(part)` → the subcommand's own work → `write_proof(..., made_with=made_with)` after a full pass only. So a failed, refused, broken-off or killed repeat refuses all unattended starts: without this the PASS of an older firmware would stay in force after a FAIL. A part that did not run again keeps its proof.
**Administrator rights:** `windows` and `pass` refuse without them (`runtime.is_elevated`, exit 11, before the question), because the game runs elevated and so do the runs that rest on these proofs.
**Window in front:** after the board has connected they print which window must come to the front and wait at most 120 s for its `<FocusIn>`; not in time → exit 3, no key sent. The line gives the window's handle, and an agent brings the window to the front by that number from a second shell, as B4 2.8 says, never by its title: the stand-in of `pass` has the game's title (H56). Allowed only because the game is closed. Once any window of the tool is in front, the tool itself chooses the right one.
**Exit codes:** 0 passed and written, 1 not passed or not written, 2 wrong use or an answer other than `y`, 3 no window in front, 11 not administrator.
**A link that breaks while a key is down:** at the end the run's own repair (B4 2.7a, `lift_after_link_loss`) taps that key once, wherever the tap goes, or it would stay down in Windows; keys that are left are named in the output for a person. No proof comes of such a run.
`title` and `link-loss` send nothing, ask nothing, open no Tk window and do not import `soak`: they may run with the game open.

**M1, `windows`.** Four own windows (Tk, one process) on both monitors, one of them minimised, one started last. Who has the focus is known from Tk's own `<FocusIn>` event of these windows; other programs count as "another window". No Windows call is needed and none is used. No key listener either; if one is added to time the keys, `block=False` (B4), or Alt never reaches Windows.
| Part | Do | Passed when |
|---|---|---|
| Order | 10 passes: from a random own window, n = 1 to 7 | every own window comes to the front in each pass within its tries, none twice before all were there; the minimised one opens. Fewer than all with more than 8 entries in the list (programs, browser tabs) → "close some windows", no pass |
| Time | `done_ns` to `<FocusIn>` | the slowest of all < `SWITCH_PAUSE_S`; else the pause becomes the slowest + 0.2 s |
| Board is no person | `HumanInputWatch` with a collecting monitor runs all the time | 0 reports in all passes, also with a held key that repeats, **and** `board_events()` rose in each of them: 0 reports is also what a deaf watch gives |
| Idle time | read before and after `connect` and after a `release_all` with no key down | neither resets it, **else step d refuses every start**: then it must read the idle time before the board connects |
| Quiet | 10 minutes with no key and nobody there | 0 reports |
| **Person** (`--person`, Hong at the PC, about 30 s, in the sitting of B4's new pairing) | four prompts while the board holds Right for 3 s: move the mouse; press a letter; press a volume key; press F12 (with the stop control's hook in place) | each of the first three reported with the right kind; from the event's stamp to `<KeyRelease>` in the test window < 0.2 s; F12 reaches the hook and gives no keyboard report |

`windows` writes the part `windows`, `windows --person` runs only the last row and writes the part `person`. Without `--person` nothing says that the last row is proven.
**What Hong sees in `--person`.** The four prompts stand in the test window in large letters, because the tool runs in the background and its console is not in view. A short "get ready" of 3 s stands before each hold. A hold in which nothing came is repeated, at most 3 times per prompt (first value); then exit 1. Hong may click the test window to bring it to the front before the first prompt. At the end the window says "Finished, thank you. Please leave the mouse and keyboard alone." or "It did not work. Please wait for the agent."
Time: `windows` about 15 minutes, 10 of them the quiet part [estimate].

**M2, first part, `pass`** (→ part `pass` of `m2.json`, about 12 minutes [estimate])**.** A stand-in for the game: a normal window with a title bar whose content is a recorded game picture in its true size on the game's monitor; its minimap dot is redrawn by the arrow keys at 12.5 px/s. Around it the real chain: `runtime.start_capture`, `HudWatch`, `WatchRules`, `FocusKeeper`, board, `HumanInputWatch`. Cases: already in front (no Alt+Tab); 1, 3 and 6 other windows in front of it; a wall on the right; hanging on a rope; the window ignores all keys (`no_focus`); a window that covers the minimap and stays (`no_focus` or 21); a second monitor window active while the game picture is free (check 2 alone says no). Passed: the good cases 5 times out of 5 each (phase 0 gate), the bad ones never `Success`, no window ever sees a key other than the six of 2.2.
- *Command:* `pass --pictures <folder> [--second-monitor X,Y]`. The folder is a recording of `record_game`; the stand-in is its first picture that shows the game free with her dot on the minimap. None → exit 2, nothing changed.
- *The windows "in front"* lie on the other monitor and cover nothing: with the game's picture covered no Alt+Tab goes out at all (2.2).
- *A bad case counts only when it is refused for its own reason* (all 5 times); refused because of the board or because no picture came is not passed. In the case of the other monitor the last picture must show the game free with an inactive title bar.
- *Already in front:* no Alt+Tab may go out. *A person's touch* ends a try at once, as in a run.
- The stand-in draws a small spot anew all the time: Windows hands over a picture only when something has changed (H77), and without one nobody could see that she stands still.

**M2, second part, `title --active <folder>[:<first>-<last>] --inactive <folder>[:<first>-<last>] [--minimap-box x1,y1,x2,y2]`,** pictures only, any time, no question. Plays recordings through `HudWatch.step`. Passed (→ part `title` of `m2.json`): in `--active` no two pictures in a row False, in `--inactive` no two in a row True, `None` in under 1 of 100 of each, at least 200 pictures each.
- *A stretch:* first and last are picture names, both included (in a recording of B1a's form, which has no names, the stamps `t_ns`). It is what follows the last `:` when that has the form `<digits>-<digits>`, because `C:/` has a colon too. A name that is not there → exit 2. **A stretch is chosen by what the character does, never by the title bar,** or the test would prove itself.
- *Active:* `data/runes/capture/wild_boar_land_2026-12-14:00000-00260` (261 pictures; the view moves in every one, so Hong is playing). The whole folder does not serve: about 760 of its 1200 pictures show an inactive title bar, and in the last 22 another program covers the game (*counted*, DES-B6R2). With today's layout 261 of 261 read as active (box `455,301,617,362`). A new recording serves as well when she moves by keys in it. A recording in which she stands (`20261223-134625-patch-check`) does not serve as `--active`: nothing but the title bar says the game had the keyboard.
- *Inactive:* the idle recording of M15, made while a terminal has the keyboard.
- *Folders of the old form* (no `session.json`) are read as in B6a 2.9 (`load_old`, with `--minimap-box`; without it → exit 2).
- *In a row* = two pictures one after the other in the stretch; one that cannot be read breaks the row, as in `_checks` (2.2), and counts for the 1 of 100. Fewer than 200 pictures → exit 1.
- *Output:* per recording how many pictures read as active, inactive and not readable, also kept as facts, and the numbers of the first two wrong ones in a row.

**No difference → nothing is written, all unattended starts stay refused, and D4 goes back to the orchestrator (§5).** Never soften the rule to make a recording pass. The one full pass in the game is the first 3-minute session.

**`link-loss --report <data/probe/<run>/link_loss_hold/report.txt>`** (→ `link_loss.json`): sends nothing, asks nothing. It proves two things: the run's own repair lifts the held keys after the link broke (B4 2.7a), and the watch for a person does not take a broken link for a person. **It starts BEFORE B4's probe `link_loss_hold`** (B6b-4a-D1), as step 7a of B4's 2.8: only so does the watch hear the five cuts, and the probe cannot listen itself, because `src/input` may import nothing of ours. Its order: `HumanInputWatch` starts (tried again until Windows lists the board) → "Listening" → it waits at most 20 minutes [first value] for the report, whose path the caller names beforehand → 1 s later the watch ends and the report is read. So the probe gets a `--run` name that was never used: when the report's folder is there already, nobody listened, exit 1. PASS only when all of this holds: one line of the report equals `link_loss_hold probe: PASS`, the whole line, and the next one is `slowest up after LINK_LOST: <n> ms` with a number (B4 2.7; seconds, because it counts the reconnecting); the report is less than 1 hour old; the watch reported nothing that is not the board's; **it heard the board again after the last cut**, a key that came at least 1 s after the last `lost_ns` of `link_loss.jsonl` beside the report (B4 2.7), or it had gone deaf at a cut and its silence proves nothing. The repair's taps are such keys: they come more than 1 s after the cut. Keys from before that second do not count: after a cut Windows goes on repeating the held keys, 0.35 to 0.48 s long in run `a6` of 2026-12-23. Path, time and the number of keys heard are kept as facts. Anything else, or no report → nothing is written, the old proof is already gone, exit 1, and all unattended starts are refused. A probe that breaks off writes no report: end the command (Ctrl+C); the old proof is gone. **FAIL goes to the orchestrator** with the report.

### 2.8 The checklist of an in-game session
Two halves: `python -m src.farm.measure.preflight --minutes <L> [--gate] --look <file.png>` checks what a program can check, the agent does the rest by eye. Text of `docs/superpowers/in-game-session.md`; each line is done or the session does not start.

**`preflight`** prints one line per point (`ok`, `NO`, what to do) and gives exit 0 only when all are ok, 2 on wrong use. It opens no board, sends nothing, asks nothing about the game. Points: runs as administrator (`runtime.is_elevated`, else the start gives 11); `refuse_start(unattended=True, looked_at=now)`, that is no needs-a-look file, all five parts of the proofs (each named that is missing or was made with other code), 10 minutes idle, with the remaining minutes printed; the budget's `result.json` (B6a 2.9) is made from today's readers and rules (`sha256`), its list `alarms` is empty and `covered_passed` is true; its hours are at least 1.0 without `--gate`, and with `--gate` at least 5 x L, 2 x L of them moving. It reads these numbers, not the verdict, which belongs to the hours of the command line: the first sessions exist to collect the moving hours, so they cannot be asked for them; free space on the drive of `data/` at least 5 GB per hour (B1a) plus 5 GB; display and standby time-outs on mains power are 0 (`powercfg /query SCHEME_CURRENT SUB_VIDEO VIDEOIDLE` and `SUB_SLEEP STANDBYIDLE`; the last two hex numbers of the output are mains and battery, so the language of Windows does not matter; *run*: both 0 here). `--look` last: `PIL.ImageGrab.grab(all_screens=True)` (*run*: both monitors, 0.3 s) into the named file, also when other points say NO, then the line `looked_at=<time.time()>`. The file goes to the agent's scratch folder, never to `data/`; `preflight --forget <file.png>` deletes it.

**As built (B6b-5; the sheet itself is the text that counts, the list below is its source):**
- `--watched` (H250): for a run Hong watches. Only administrator, the needs-a-look note, disk and the two time-outs are checked; when all are ok it asks five questions on its console (he watches to the end; the game free and the minimap whole; where the character stands; no other player; pet and potions). Only `y` is a yes, and only from a real console (`isatty`), so an agent's shell cannot answer for him. Without `--watched` nothing is asked: nobody is there.
- The start without a person has one more point: `BOT_TEST_SEEN` in `preflight.py`, False as long as the Lie Detector is known only from pictures of other players (H249). So it says NO today, whatever the rest says. Set it True when H249 falls.
- The note, the proofs and the idle time are asked one by one, not through one `refuse_start(unattended=True)`, which would name only the first.
- `result.json` is read from `data/farm/budget/` of the main folder, or `--result <file>`. A gate needs 5 x L hours, but never under the 1.0 that every start needs.
- `--look` writes only a new file and marks it inside the PNG; `--forget` deletes only a file with that mark, younger than a day.

```
A. Once per sitting
 1. Hong has said in this session what he allows. Flashing, link_loss_hold, M1, M2 "pass": only when he has said that MapleStory is closed.
 2. The phase report says which gate this is, its length L (first ever 3 minutes), and what is measured.
 3. Before the first unattended key: the probe link_loss_hold has passed on this board and this PC, focus_check link-loss has written it down (start it before every run of the
    probe, also a failed one), and windows, windows --person, pass and title have passed. Failed or not run → no unattended session of any kind, not even a measurement.
    After new firmware or a new pairing: delete m1.json, m2.json and link_loss.json in data/farm of the main folder, then run link-loss with the probe, windows, windows --person, pass and title again.
    After a change of anything in src/screen or assets/hud run title again (pictures only, a few minutes); after a change of src/farm/human_input.py run windows --person again:
    Hong is needed for half a minute with the game closed, so give him the text of the refusal. The start refuses until then, also when only this checkout has the change.
 3a. The budget has been run since the last change to the readers or rules: python -m src.farm.measure.false_alarms --set <set.json> --class-key kanna --hours 1.0 --moving-hours 0
    (before a gate of L hours: --hours 5xL --moving-hours 2xL).
 4. preflight (with --gate before a gate run). "NO" on the idle time: wait. After an earlier run that means 10 minutes after its last key.
    "NO" because the terminal is not elevated: only Hong can change that (H174); stop.
B. In the 5 minutes before the start: look at the picture of both monitors. Go on only when
 5. the game lies open on the second monitor, nothing over it, the character stands on the farm map and is alive
 6. no lock screen, administrator prompt, message box, full-screen remote window; no question waiting in a terminal; no more than 8 windows open:
    count them on the taskbar in the picture, minimised ones too; no program lists windows (H56)
 7. no other player's dot. After an end by "other_player": two such looks at least 5 minutes apart
 8. the pet is out, if the profile leaves the picking up to it
 9. delete the picture (preflight --forget)
 9a. While needs_look.json is there, no agent starts anything that sends keys to the game, a walk or a rune run with a person there included (H186).
C. Start, from an administrator terminal, never with the app's Start button (H187):
10. python -m src.farm.run --map <csv> --profile <file> --minutes L --looked-at <time>      in the background, so that the agent can go on looking
D. While it runs
11. Start nothing that opens a window, not even for a moment: it takes the keyboard. No remote control, no software that makes mouse or key input: it ends the run with 23.
12. Look at the newest recorded picture about every 15 s. Wrong → create data/farm/stop_now in the main folder. Never Ctrl+C, never kill the process.
13. Do not touch the PC. If a person comes: the run ends by itself.
E. After every end
14. Read stop.json, farm_summary.json, `python -m src.farm.needs_look show`.
15. A file is there: rule §4.6, point 3. Look at the last 10 s and at a live picture. Anything lay over the game → a second agent, with the pictures and the rule only. A Lie Detector, a test, a question, a message from a person, the login screen, no picture, or two different answers: stop here, only Hong clears.
    Live picture: preflight --minutes <L> --look <file>; it is taken also when other points say NO.
    Clear: python -m src.farm.needs_look clear --cause "<what>" [--second "<what the second agent saw>"]; never delete or edit the file.
16. Never start again by yourself after an unknown window or a death before 15 is done and the cause is written down or repaired.
17. Write down what was seen, also when nothing was wrong. The pictures join the set of M15. Was the end right? A false alarm: §7.
```
After a clean end no human is needed: the next session starts at B, 10 minutes later.

**A person's input in the phase 1 gate** (ruled, ADJ270 item 3). It needs a real device, so it is staged with the game closed in M1 (`--person`: mouse, letter, volume key; same code, same board, elevated). No input is made by software while the game is open (H169). In the game three things stand in for it:
1. every start shows that the watch hears the board's keys while the game has the keyboard (2.2, `DEAF`);
2. at every end of a watched session, the time limit included, the time from the trigger to all keys up is under 0.2 s, read from the release record in `farm.jsonl` (change 10); every cause and the time limit stop the keys the same way;
3. no `watch_dead`.
The first real touch by Hong in any run is then checked in `farm.jsonl`. Over 0.2 s, or a touch he says did not stop the run, takes the gate back. Until his first touch the phase report says: "stop at a person's touch: measured with the game closed, and in the game only by the board's own keys".

### 2.9 Numbers
| Name | Value | Where from |
|---|---|---|
| `IDLE_NEEDED_S` | 600 s | H169 |
| `LOOK_MAX_AGE_S`, `SEE_S`, `PLAYER_LOOK_S` | 300, 5, 2 s | §3.1 [first values]; 2 s is `Presence`'s time |
| `WATCHES_S` | 5 s | B6a [first value] |
| `MAX_TABS`, `PASS_S`, `SWITCH_PAUSE_S` | 7, 20 s, 0.5 s | §5; the pause is checked by M1 |
| `PROOF_S` | 20 s | [first value] the usual proof takes 3 to 8 s |
| `HEAR_S` | 0.5 s | ADJ270 [first value]; a report is expected within 20 ms |
| `CHECK_S` | 1.2 s | [first value] at least 4 pictures at 0.2 s, also when each needs a search of the whole monitor; M4 measures that search |
| `STILL_S`, limit | 1.0, 5 s | §5; the limit [first value] |
| `TAP_MS`, `MOVED_PX`, `TAP_LOOK_S`, `MAX_TAPS` | 240 ms, 2 px, 0.5 s, 6 | 2.2, *run*; M2 checks them |
| age of a probe's report; repeats per prompt of `--person`, "get ready", hold | 1 h; 3, 3 s, 3 s | DES-B6R2 [first values] |
| beat of `human-input` | every 0.25 s | `WATCH_SILENT_S` = 3 s, so 12 missed ones |

### 2.10 Every error and stop path
| What fails | What happens |
|---|---|
| Raw input cannot be registered, or another part of the process registers it later (the later one gets it all) | Failure → 29 at step c. The later case would be silent: **no other code in the process may register raw input** (test: `RegisterRawInputDevices` stands in one file of `src/`) |
| Raw input does not arrive while the game is in front | `DEAF` → 29 after the proof, before any farm key; so no run at all, which H169 wants |
| A proof cannot be deleted before its test is repeated, or the lock of the proof files is not got in 10 s | exit 1, the test does not run |
| The title reader or the watch has changed since its proof, or the start comes from a checkout with other code | `refuse_start` refuses an unattended start and names the part (2.3) |
| The probe fails or breaks off when it is repeated without a flash | `link-loss` runs all the same and takes the old proof away (2.7) |
| `human-input` hangs or raises | 29, after 3 s or at once |
| The link breaks while a key is down | The board can send nothing any more, and the run ends (`link_down`). Whether Windows lifts the key is unproven: hence the third proof in 2.3 |
| The board leaves and comes back during a run | The link's own end (`link_down`); its new handle is announced by an arrival first, so its keys are never a person's |
| `stop()` when the thread does not end within 2 s | One log line; the thread is a daemon and only logs into a monitor that is over |
| The session is locked or an administrator prompt is up | No raw input reaches us from there, but the picture stops or is covered: 21 or 28. In a start: step b |
| Positions stop coming during the proof | `_still` or the tap finds nothing → `no_focus`; or 28 first |
| Exception in `run_start_checks` | Not caught here: the session maps a crash (7), `ended()` runs, the file stays |
| `mark_running`'s file cannot be completed, or another run's file lies there | B6a 2.5, 2.12 |

### 2.11 Every class (H198)
Nothing here names a class, a skill or a map. The proof uses walking, which every class has, not its side move. Night Lord (flash jump) needs: nothing in these files; its `MoveSet` brings numbers without a source, so step a4 refuses an unattended farm run with `side.usual_px of Night Lord has not been measured` until M5 has run (measurement plans are let through); its profile sets `needs_mp`. A class without MP: `needs_mp = False`, and step b does not ask for it.

## 3. Traps in the code this touches

| Where | Trap |
|---|---|
| `InputLayer.tap` | About 116 ms, 1.5 px: too short for a proof by the dot (2.2). Use `walk`, which takes any single key, also Up and Down |
| `InputLayer.walk(..., stimulus_ns)` | With a stimulus the layer sleeps first and sends afterwards, whatever `release_all` did meanwhile. Here no stimulus is given, and `stopped()` is asked directly before each call |
| `InputLayer._play` | On an uncertain error it has already called `release_all` once; a second call here is not needed |
| `MinimapPositionSource.read` | Gives each picture once and remembers the size of the first one: use the run's own object (`RunParts.positions`), do not make a second. `wait_new` is not in the protocol `PositionSource` |
| `BleLink.connect` | Returns when the board has answered a ping; Windows may list its keyboard later: the 3 s of `start()` |
| `runtime._install_hook` | Swallows F12 with a low-level hook on the thread `stop-hook`. The watch has a thread of its own; two message loops on one thread would starve each other |
| `ctypes.WinDLL("user32")` | Every call gives a new object with its own `argtypes`. Set all of them for handles (`HWND`, `HANDLE`, `LPARAM`): without them 64-bit handles are cut |
| `WM_INPUT` | `DispatchMessageW` is needed after reading, or Windows does not free the data. The data is gone afterwards: read first |
| `tests/test_anti_cheat_names.py` | Bans 15 names under `src/` and `tools/`, comments included. `GetRawInputDeviceInfoW`, `CreateWindowExW`, `GetLastInputInfo`, `MsgWaitForMultipleObjectsEx` are not among them. Do not look a window class up by its name, and do not use Tk's or Windows' question for the active window in `focus_check.py`: `<FocusIn>` is enough |
| `src/input/harness/soak.py` | Imports the listener, which holds the question for the front window. `focus_check.py` imports `soak` inside `windows` and `pass` only, after the arguments; `src/farm/` outside `measure/` never does (test: scan imports) |
| `ImageGrab` | Its size depends on whether the process is DPI-aware (*run*: 5760x2160 for both monitors). Fine for looking, not for coordinates |
| Git Bash | Turns `/query` of `powercfg` into a path; `subprocess.run([...])` does not |

## 4. Build plan
Code under `src/` cannot import a stand-in of `tests/`, so each unit waits for the modules it imports; stand-ins are only for objects handed in by tests.

| Unit | Waits for |
|---|---|
| 1 | B6a's units 1 to 3 (`safety.py`), B4's U1 (`BOARD_PNP`) |
| 2 | B6a's units 1 to 3, B1a's U1 to U3 (`HudWatch`), B4's U4 (`switch_window`) |
| 3 | 1, 2, B6a's unit 4 (`run_end.py`), B2b's F1 (`RunParts`), B8's U1 and U2 (`load_farm_file`, `validate_farm`), B3's kit, B10's `unsourced` (unit a) and `numbers_used` (unit c1) |
| 4a | 3, B1b's U2b (`HudWatch` with the overlay finder) |
| 4b | 4a (same file), B6a's unit 5a (`load_old`) |
| 5 | 3, B6a's units 5a and 5b (`result.json` with `covered_passed`) |

1 and 2 may run side by side. The sitting of B4 2.8 needs 4a, not 4b. B2b's F3 needs 1 to 3. Each unit: tests first, `tools/check.py` before the end, basedpyright baseline unchanged, `state_dir` is `tmp_path` (B6a's fixture guards it).

### Unit 1: `src/farm/human_input.py`. Estimate ~80k. **Subtle: threads, timing, privacy**
Start from `scripts/des-b6b/raw_probe.py`. Stand-in: a list as monitor; a scripted `RawSource`. Tests `tests/farm/test_human_input.py`, red before the code:
1. `test_is_board`: new name, both parts, upper and lower case → True; the old numbers, USB keyboard, mouse, empty → False.
2. `test_board_keys_are_nobody`; `test_any_other_device_is_a_person` (three kinds, handle 0, name `None`); `test_f12_is_dropped`, `test_f12_of_any_keyboard`.
3. `test_a_device_that_arrives_later_is_known`; `test_a_reused_handle_gets_its_new_name`.
   `test_board_keys_are_counted_and_nothing_else_is_kept`: keyboard events of the board count, F12 too; its media keys, other devices and arrivals do not; the watch holds a number and no key.
4. `test_beats_without_events` (4 or more in 1 s) and `test_beats_under_1000_events_a_second` (at most 6 a second).
5. `test_start_fails_without_the_board`, `test_start_waits_for_a_board_that_comes_after_1_s`, `test_devices_that_come_and_go_during_the_wait` (200 arrivals and removals while `start()` waits: no exception), `test_open_fails`: `Failure`, and `hold(WATCH_DEAD)` was called; no thread is left; for `test_open_fails` the sentence has no error number and `log` got it.
6. `test_a_raising_source_holds_watch_dead` (with the sentence of 2.1, no error text in it; `log` got the exception's type and text); `test_a_log_that_raises_does_not_lose_the_hold`; `test_stop_twice_and_without_start`; `test_start_stop_start` with the real `WindowsRawSource`, 20 times: no window, registration or thread is left (marked `slow`).
7. `test_no_key_code_leaves`: a scripted key event with an odd key value; the value is in no report, log record, `repr` or attribute.
8. `test_idle_wraps`: tick 5, last input 0xFFFFFFF0; `None` when the call fails.
Done: green; the real source runs 60 s on the PC and lists its devices, output in the notes (device kinds only). On the board only: M1.

### Unit 2: `src/farm/focus.py`. ~90k. **Subtle: key release, threads, timing**
Stand-ins: a fake clock; a scripted world `FakeDesk` (list of windows in the order of last use, one of them the game with a dot, wall, rope; answers `switch_window` and `walk` as Windows would, and makes the `HudState`s). Not `SimLink`. Tests `tests/farm/test_focus.py`:
1. `test_already_in_front_sends_no_alt`; `test_game_is_kth_window` for k = 2 to 8; k = 9 → `Failure`; each window is visited once.
2. `test_only_six_keys_before_success`: over 500 random desks. `test_no_arrow_before_both_checks`: no arrow goes to a window other than the game's.
3. `test_unreadable_title_bar_never_passes`; `test_free_game_without_keyboard_does_not_pass`.
4. `test_covered_at_the_start_sends_nothing`; `test_dead_at_the_start_sends_nothing`; `test_the_refusals_are_whole_sentences` (both starts, and `unsure` for 5 s in the proof: `Helix did not look for the game, because ....` and `Helix pressed no arrow key, because ....`, no code word).
5. `test_focus_pass_calls`: exactly `True` once before the first Alt+Tab, `False` once before the first tap; only `False` when nothing was needed and in manual mode; none after a `Failure`.
6. `test_a_failed_switch_ends_the_pass`, one case per `InputError` (the sentence has no `InputError` value, `log` got it); `test_a_failed_tap_says_no_board_error_name` (the same for `walk` in the proof); `test_20_seconds`.
7. `test_stop_at_every_point`: `stopped` turns True at the k-th question, for all k: no send afterwards, back within 0.1 s of the clock.
8. Proof: wall right, wall left, one short tap, knock-back against and with the tap, rope, portal (Up is never sent unless Down moved her), a title bar that goes inactive between two taps (no further tap), `unsure` for 5 s; `test_the_proof_ends_after_20_s` (readings that flicker, and a wait of 5 s for a clear picture that begins at 19 s: no tap begins after `PROOF_S`, but the UP after a DOWN that moved her does).
   `test_a_deaf_watch_ends_the_start_before_any_farm_key`: the count never rises, and it rises only during the Alt+Tab part: both give `DEAF`; it rises 0.3 s after the last tap: `Success`. `test_board_events_has_no_default`.
9. `test_rules_are_real`: with B6a's `WatchRules` and `SafetyMonitor`: a wrong window for 1.7 s in the pass does not end it; the same window 1.0 s after it does.
Done: green, 0 keys after a stop over 500 random desks (seeds printed). On the board only: M2 first part.

### Unit 3: `src/farm/start.py`. ~105k. **Subtle: order, evidence of an end can be lost**
Stand-ins: scripted `HudWatch`, B8's and B10's functions replaced by the test (lines of §4.11). Tests `tests/farm/test_start.py`:
1. `refuse_start`: each of the five, and their order; each of the five parts missing alone refuses an unattended start and names its command, and refuses no attended one; a damaged proof file counts as missing; the file refuses an attended start too; `looked_at` in the future; idle 599.9 and 600.
2. Each row of 2.4 gives its code and reason, and no later step was called (a journal of calls); the whole order a to e; `test_no_key_before_e`.
3. Step b: a window already there is refused after 1.0 s and not before; a window that closes at 3 s starts; no state at all; MP `None` with and without `needs_mp`; EXP `None`; another level is one line.
4. Step c: a watch that never beats → 29 after 5 s; a player who is there → 15; the player watch looked for 1 s only → waits.
   Step e: `DEAF` gives 29 `watch_dead`, in an attended start too; every other text gives 24.
5. Step d: 30 s of idle → 23 in an unattended start, not asked otherwise, asked after c.
6. `not_measured`: a class with one number without a source that its route uses; the same with `measuring`; the same when the route does not use it; the text names no `--phases`.
7. `close_run`: all paths of 2.5, an exception in each called function (file stays, stop file gone, sound or not), `reached_ready=False` takes no look, a repeated `clear` never happens on an error; `hud=None` with and without `reached_ready`; the stop file after each listed end → the file stays, with the detail of the first end or `An agent asked for the stop.`; another run's file → untouched, its stop file too.
   Proof files: `write_proof` keeps the other parts; `forget_proof` takes one out; a part of the wrong file is refused; `test_write_proof_has_no_default_folder`; `test_only_two_files_write_proofs` (the source scan of 1.3).
   The sum: `test_a_changed_reader_voids_title` (a file of `src/screen` and one of `assets/hud`), `test_a_changed_watch_voids_person`, `test_line_endings_change_nothing`, `test_pycache_changes_nothing`, `test_a_changed_note_changes_nothing`, `test_the_other_parts_have_no_sum`, `test_a_proof_without_a_sum_is_refused` (`title`, `person`, `link_loss`); `test_the_refusal_tells_hong_what_to_do` (it names mouse, letter, volume key, F12, half a minute, the game closed and the command). The tests give `proof_sum` a made-up checkout through a module constant.
   The lock: `test_two_commands_at_once` (two threads write two parts of one file 200 times: none is lost, none that was deleted comes back); `test_a_held_lock_is_a_failure`.
8. `test_stop_during_every_step`.
Done: green, and a start through `RunSession` with B2b's extras or their stand-in on a fake link: 20 starts, each with one random fault, each with one defined end.

### Unit 4a: `src/farm/measure/focus_check.py`: frame, `link-loss`, `windows`, `--person`, `pass`. ~95k. **Subtle: sends keys, board**
The frame is the order, the exit codes, the rights and the window in front of 2.7. `title` is not a subcommand yet: exit 2, as for every unknown word, and unattended starts stay refused because its part is missing.
Tests `tests/farm/measure/test_focus_check.py`: an answer other than `y` → exit 2 before listener, link, window or key; judging of passes from made-up focus events; proofs written only on a full pass, `windows` alone never writes `person`; `test_a_failed_repeat_removes_the_old_proof` for `windows`, `person`, `pass`, `link_loss`, and the same for an answer `n`, a missing report and an exception in the middle; `test_a_proof_that_cannot_be_deleted_stops_the_test`; `test_the_sum_is_the_one_of_the_beginning` (`human_input.py` of the made-up checkout changes during the test: the proof is written with the old sum and does not count); not administrator → 11 without a question; no window in front → 3 without a key; a pass with 0 reports and no board event fails; `test_the_verdict_must_be_the_whole_line` (`xlink_loss_hold probe: PASS`, `... PASS (note)`), `slowest up after LINK_LOST: none ms` and `none` refused, a FAIL report, a report of another probe, an empty file, no file, a report 2 hours old (only the true, fresh PASS writes; after each other one the old proof is gone), and so do a probe that had begun before it listened, any input that is not the board's, and a watch that heard nothing; `link-loss` imports neither `soak` nor `tkinter`; the prompts of `--person` stand in the window, a hold without input is repeated 3 times and then ends with 1; the stand-in game window moves its dot by real Tk key events. In-process rehearsal: `pass` with a fake link that sends its keys to the Tk windows as Tk events, all cases of 2.7.
Done: green. **Then, one sitting with Hong's word that the game is closed (B4 2.8, steps 7 to 7d, before the soak of 45 minutes): `focus_check link-loss` with B4's `probe link_loss_hold` started after it, `windows`, `windows --person` (Hong, 30 s), `pass`.** So this unit must be merged before that sitting.

### Unit 4b: `focus_check title`. ~35k
Adds the subcommand to the file of 4a. Tests in the same test file: made pictures (pass, flicker, unreadable, too few); a stretch takes both ends, an unknown name → exit 2, a path with a drive letter and no stretch; both forms of folder; `title` in `test_a_failed_repeat_removes_the_old_proof` and in `test_the_sum_is_the_one_of_the_beginning`; `title` imports neither `soak` nor `tkinter` (`link-loss` still does not either).
Done: green; `title` run on the active stretch named in 2.7 and an inactive one, output in the notes. The proof is written only with a real idle recording (M15); until there is one, the run uses a temporary `state_dir`.

### Unit 5: `src/farm/measure/preflight.py` and `docs/superpowers/in-game-session.md`. ~55k
Tests: each point alone turns the exit to 1; output of `powercfg` in German and English; a `result.json` with another sha256, one alarm, or `covered_passed` false is refused; `test_the_first_session_can_start` (1.0 hour, 0 moving, a failed verdict for the default hours: ok without `--gate`, NO with it); a changed watch prints the text for Hong of 2.3; `--look` writes its picture also when another point says NO; `--look` writes only to the named file and refuses a path in `data/`; `--forget` deletes only a file it made (`.png`, younger than a day). Done: green, one run on the PC in the notes. Root `CLAUDE.md`: a pointer to the checklist, and `focus_check` in the list of tools that send keys.

**Afterwards:** B6a's unit 6 runs whole ends with this piece.

## 5. Open facts

| Fact | Settled by | Until then |
|---|---|---|
| Order of Alt+Tab, minimised windows, browser tabs in the list, time of a switch | M1 | unattended starts are refused in code |
| Whether the run's own repair lifts a key that was down when the link broke (O-B4-1, B4 2.7a) | `focus_check link-loss`, then beside it the probe `link_loss_hold` | every unattended start is refused in code |
| Whether the board's connection or an all-up report resets Windows' idle time | M1, "Idle time" | step d as written; if it does, the idle time is read before the connection |
| Whether F12, swallowed by the hook, shows in raw input | M1 `--person` | both cases handled |
| Whether raw input goes on when an administrator window is in front | M1, which runs elevated, so its own windows are; in the game every start shows it by the board's own keys (`DEAF`) | [inference] yes for an elevated Helix. If the game keeps it from us, no run starts |
| Whether the game or Windows itself makes input without a device (handle 0) while the game is open; until this is known each would end a run with 23 | no key needed: `HumanInputWatch` with a collecting monitor runs beside the 1-hour idle recording of M15; 0 reports expected | counts as a person |
| Whether a real mouse is heard with the game in front | Hong's first touch in any run | said in the phase report and the end summary (2.8) |
| Whether the old recording can still be read after the patch of 2026-12-22 (new layout values) | first run of `title` | if not, 200 pictures (40 s) are needed while Hong has the game in front; it goes into the one request to him |
| Difference of the title bar in the game (O4) | M2, second part | no unattended start; D4 comes back if there is none |
| Whether the dot follows at 240 ms, and how fast she climbs (`_rope_obeys` needs 2 px in 0.24 s) | M2, first full pass; climbing: pictures of any walk that leaves a rope | a rope that is too slow gives `no_focus`, one start lost |
| Whether `ImageGrab` shows the game's picture or black | first `--look` with the game open | black → the agent uses the newest recorded picture for the game and the grab for the rest |
| Whether Windows lists the board under the new numbers | B4's new pairing | `start()` refuses with the reason |

## Proposed shared changes

1. **Idle time through `FarmParts` has no way in (§4.11).** `FarmParts.idle_seconds` exists, but neither `refuse_start` nor `StartParts` can take it. `refuse_start` gets the keyword `idle: Callable[[], float | None] = idle_seconds`; `StartParts` gets the last fields `idle_seconds: Callable[[], float | None] = idle_seconds` and `needs_mp: bool = True`. The second: step b of §3.1 demands a readable MP, and a class without MP (H198) could never start. B2b fills both.
2. **`FocusKeeper.__init__` gets the keyword `clock: Clock | None = None`** (§4.11); B2b passes `RunParts.clock`. Reason: as `now_ns` in B6a's change 4. `FocusKeeper` and `HumanInputWatch` also get `log: Callable[[str, bool], None] | None = None`; B2b passes `RunParts.log`. Reason: no sentence for the user carries a board error name or a Windows error number (H151).
3. **§5, the pass, point 3:** the early end after two tries that changed nothing on either monitor is left out (2.2).
4. **§5, the proof, points 2 and 3:** taps alternate Right, Left, up to six; two in a row that both worked are the proof; each is `InputLayer.walk(key, 240 ms)`; the rope test comes after the first two failed and is not the end when it fails.
5. **B6a 1.3:** `focus_pass(False)` on the manual path is called by `FocusKeeper`, as §5 says, not by `run_start_checks`.
6. **`refuse_start` also refuses an unattended start without `m1.json`, `m2.json` and `link_loss.json`** in `STATE_DIR` (§5, condition 4, in code; the third is B4-R5, accepted by the orchestrator). §5, "Conditions before the first Alt+Tab", gets point 5: the probe `link_loss_hold` has passed. The files have five parts (1.3), and `write_proof` takes the part and has no default folder and no default for `made_with`: B2b's fixtures (2.8 there) call it, with `made_with=proof_sum(part)`, once for each of `("m1", "windows")`, `("m1", "person")`, `("m2", "pass")`, `("m2", "title")`, `("link_loss", "link_loss")`. A proof of `title` or `person` made with other code counts as missing (1.3, "The sum"; `person` by the ruling DES-B6R2-D1). Undo of the last: take `person` out of the table in 1.3.
7. **§7, phase 1 gate (accepted, ADJ270 item 3, with two conditions).** Instead of "A staged human input ends the run within 0.2 s.": "A person's input ends the run within 0.2 s: staged with the game closed in M1 (mouse, letter, volume key; same code, same board, elevated). No input is made by software while the game is open (H169). In the game three things stand in for it: every start shows that the watch hears the board's keys while the game has the keyboard (§3.1, step e); at every end of a watched session, the time limit included, the time from the trigger to all keys up is under 0.2 s (every cause and the time limit stop the keys by the same way); no `watch_dead`. The first real touch by Hong in any run is then checked in `farm.jsonl`. Over 0.2 s, or a touch he says did not stop the run, takes the gate back."
   *Condition 1:* `m1.json` needs the part `person`, made with administrator rights (2.3, 2.7). *Condition 2:* the check `DEAF` at every start (2.2, 2.4). For it §4.11 gets `HumanInputWatch.board_events() -> int` and the required keyword `board_events: Callable[[], int]` of `FocusKeeper.__init__`; B2b passes `human.board_events`, and its `SimHuman` counts the steps its link plays. §3.1, step e: "`watch_dead` (29) when the watch did not hear the board's keys".
   Undo: take `DEAF` out; the gate sentence is text. On the list for the end summary to Hong: a real mouse with the game in front stays untested until he touches it.
8. **M1 needs 30 s of Hong,** in the same sitting as B4's new pairing: one mouse movement, one letter, one volume key, F12. The request to Hong (§6) gets this line; its words are in B4 2.8.
9. **§5, "Conditions before the first Alt+Tab": 2 to 5 are for unattended starts only (proposed).** "All of them hold, otherwise no key goes out and the run does not start." → "Condition 1 holds for every start. Conditions 2 to 5 are for unattended starts; an attended start does not ask for them. If one that applies does not hold, no key goes out and the run does not start." Reason: `refuse_start` (2.3, step 2) and step d already work so. In an attended start a person sits there and has F12, his touch of the PC ends the run from step c on, and with a wrong picture the pass sends nothing but Alt, Tab and arrows. Undo: ask for the proofs in every start (one line in 2.3).
10. **The time of the release in `farm.jsonl` (B2b with B9; needed by change 7).** After a stop one record with the time at which the board confirmed the first successful `release_all` (`SendReport.done_ns`) and its distance from the trigger. Proposed for §4.11, `records.py`: `class ReleaseRecord: source: str; trigger_ns: int; done_ns: int; after_ms: float`, part of `FarmRecord`; `source` = the trigger's. Written once per run by `FarmExtras`, after the keys are up and never before them; no confirmed release → no record, and that end does not count for the gate.
