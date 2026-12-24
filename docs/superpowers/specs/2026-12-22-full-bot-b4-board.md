# DES-B4: the board. Wire version 2, firmware, identity, input layer

Status: buildable design, 2026-12-22. Code read at `p2-bot` (`git show p2-bot:<path>`), design at `p2-design` §4.4, §4.11, §5, §9. Marks: *run* = executed for this file (scratch `scripts/des-b4/`, gitignored), *source* = read in the named file, *[inference]* = own deduction.

## 1. Scope, inputs, gives and takes

In scope: `src/input/protocol.py`, `actions.py`, `input_layer.py`, `link.py`; `src/input/harness/vk_codes.py`, `listener.py`, `probe.py`, `faults.py`; `firmware/`; `src/route/sim/link.py`; their tests; `firmware/README.md`.
Not in scope: who calls `cast` (B2), Alt+Tab pass and M1 (B6), profile files (B3), air and up jumps as moves (a later unit, 2.10), `src/route_view` (B10).

**Gives** (all in §4.11, none renamed; the argument `stopped` is the accepted addition P1 of B2a):

| Name | Module | Unit here | Thread | Notes fixed here |
|---|---|---|---|---|
| `Key` (75 members), `key_from_name`, `key_name`, `BOARD_PNP`, `MoveKeys` | `src/input/protocol.py` | U1 | any, pure | table in 2.3; `key_name` raises `ValueError` for zero or several keys (a bug of the caller) |
| `InputLayer(link, model, keys=MoveKeys(), stopped=None)`, `.cast`, `.switch_window` | `src/input/input_layer.py` | U4 | route-run | `Success` = the board reported the end, all keys up; count from `record.report.done_ns` (`perf_counter_ns`). `stopped`: 2.5, last bullet |
| `SimLink(world, clock, params, keys=MoveKeys(), on_other=None)` | `src/route/sim/link.py` | U5 | the simulator's | `on_other(keys, t_end_ns)`, simulator clock; raises `UnknownMove` (2.9) |

**Takes:** nothing from siblings. `B4` is in build step 1. `InputLayer` and `SimLink` of one run must get the *same* `MoveKeys`; that is the job of whoever builds them (`session.py`, B2b, through `RunExtras.move_keys()`).

## 2. Design

### 2.1 Byte layout of every message, version 2

All fields little-endian. Characteristics, service and their UUIDs are unchanged. PC to board, one GATT write with response:

| Command | Bytes | Layout |
|---|---|---|
| PLAY | 5 + 3n, n = 1 to 16, at most 53 | `ver u8 = 2` · `op u8 = 1` · `seq u16` · `n u8` · n times { `delta_100us u16` · `event u8` } |
| RELEASE_ALL | 4 | `ver = 2` · `op = 2` · `seq u16` |
| PING | 4 | `ver = 2` · `op = 3` · `seq u16` |

`event`: **bit 7 = 1 down, 0 up; bits 0 to 6 = key code.** Code 0x04 to 0x65 is the HID usage number of page 0x07 itself. Code 0x78 to 0x7F is modifier bit 0 to 7 of report byte 0: 0x78 left Ctrl, 0x79 left Shift, 0x7A left Alt, 0x7B left GUI, 0x7C to 0x7F the same on the right. Example: teleport left, seq 2 = `02 01 0200 04 | 0000 d0 | 2c01 88 | 2003 08 | c800 50`.
`delta_100us` = time since the step before (step 0: since t0), in 0.1 ms. Sum at most 100 000 (10 s).

Board to PC, one notification each. Layouts are those of version 1; only the version byte changes:

| Answer | Bytes | Layout |
|---|---|---|
| ACCEPTED | 8 | `2` · `0x81` · `seq u16` · `t0_us u32` |
| DONE | 13 + 2n | `2` · `0x82` · `seq u16` · `status u8` (0 OK, 1 NOTIFY_FAILED, 2 DISCONNECTED, 3 ABORTED) · `fail_step u8` (0xFF none) · `rc i16` · `t0_us u32` · `n u8` · n times `late_us u16` |
| REJECTED | 5 | `ver` · `0x83` · `seq u16` · `reason u8` (1 BAD_VERSION, 2 BAD_LENGTH, 3 BAD_SCHEDULE, 4 QUEUE_FULL, 5 UNKNOWN_OP, 6 HID_NOT_SUBSCRIBED) |
| PONG | 17 | `2` · `0x84` · `seq u16` · `itvl u16` · `latency u16` · `timeout u16` · `mtu u16` · `flags u8` (1 bonded, 2 encrypted, 4 authenticated, 8 subscribed) · `board_us u32` |

**Frozen for every later version:** the first four bytes of a command (`ver, op, seq`) and the whole REJECTED answer. This is what lets any PC program name any board as too old or too new.
Unchanged: `MAX_STEPS` 16, `MAX_CMD` 53, `MIN_PONG_MTU` 56, `MAX_TOTAL_DELTA`, all time-outs of `link.py`, start jitter, the retry window of `notify_retry.h`.

### 2.2 What makes a schedule valid, and in which order it is checked

Board, `proto::parse` (first failure wins): empty → BAD_LENGTH; `ver != 2` → BAD_VERSION; len < 4 → BAD_LENGTH; unknown op → UNKNOWN_OP; RELEASE_ALL or PING with len != 4 → BAD_LENGTH; PLAY len < 5 → BAD_LENGTH; n outside 1..16 → BAD_SCHEDULE; len != 5 + 3n → BAD_LENGTH; then per step: (a) the code exists, (b) no down of a key that is down, no up of a key that is up, (c) at most 6 keys that are no modifiers are down; then nothing is down at the end; then the sum. Every one of the last group is BAD_SCHEDULE. A refused command presses nothing, because nothing is sent before `parse` has returned 0.

PC, `validate_schedule(steps)` on masks (first failure wins; the message must contain the words in quotes, the tests match them): "step count"; per step: "unknown key" (a mask bit without a `Key`), "per-step delta", "exactly one key", "six keys"; then "last mask"; then "total delta". "Exactly one key" is the PC form of rule (b): a second down or up of the same key leaves the mask unchanged.

Decision: `parse` keeps the running HID report itself, not a separate set of keys, and **stores the finished 8-byte report with each step**. The executor only sends what was checked, so the checked state and the sent state cannot drift apart, and there is no key state left to get wrong in the time-critical loop. `Command` grows from 136 to 200 bytes (*run*: `sizeof`), but `parse` no longer needs its local copy of the steps, so the deepest stack use falls.

```cpp
constexpr uint8_t VER = 2;
constexpr uint8_t DOWN_BIT = 0x80, CODE_MIN = 0x04, CODE_MAX = 0x65, MOD_MIN = 0x78;
struct Step { uint32_t t_us; uint8_t report[8]; };   // the HID report to send at t_us: [modifiers, 0, k0..k5]
// One event on the running report. False: unknown code, a key already in that state, or a seventh key.
inline bool apply_event(uint8_t r[8], uint8_t ev) {
    const uint8_t code = ev & 0x7F;
    const bool down = (ev & DOWN_BIT) != 0;
    if (code >= MOD_MIN) {
        const uint8_t bit = (uint8_t)(1u << (code - MOD_MIN));
        if (((r[0] & bit) != 0) == down) return false;
        r[0] ^= bit;
        return true;
    }
    if (code < CODE_MIN || code > CODE_MAX) return false;
    int i = 2;
    while (i < 8 && r[i] != 0 && r[i] != code) ++i;   // the key's place, or the first free one
    if (i == 8) return false;                         // six others are down
    if ((r[i] == code) == down) return false;
    if (down) { r[i] = code; return true; }
    for (; i < 7; ++i) r[i] = r[i + 1];               // close the gap, so the used places stay together
    r[7] = 0;
    return true;
}
inline bool all_up(const uint8_t r[8]) { for (int i = 0; i < 8; ++i) if (r[i]) return false; return true; }
```
In `parse` the step loop is `if (!apply_event(r, p[2])) return BAD_SCHEDULE; sum += get_u16(p); out.steps[i].t_us = sum * 100; memcpy(out.steps[i].report, r, 8);` with `uint8_t r[8] = {0}` before it and `if (!all_up(r)) return BAD_SCHEDULE;` after it. It writes into `out` directly; on a refusal only `out.seq` means anything (callers read nothing else, *source* `onWrite`, `loop`). `mask_to_report` is deleted.
*Run:* this parser built with `g++ -std=c++17 -Wall -Werror` gives the expected result and the expected reports for all 41 command vectors of the appendix.
The order of the keys inside the report changes from "bit order" to "order pressed". Windows does not care: the HID 1.11 specification calls the order of an array field insignificant [from memory, not looked up; the `keys` and `delivery` probes prove it].

### 2.3 Keys: names, bits, codes, Windows codes

`class Key(IntFlag)`: old bits 1 to 64 unchanged (`steps.jsonl` holds them as numbers). New bits in this order, **append only from now on**:

| Bits | Members | Wire code | Windows key code (`VK_BY_KEY`) |
|---|---|---|---|
| 2^0..2^6 | LEFT RIGHT UP DOWN E ALT SPACE | 50 4F 52 51 08 7A 2C | 25 27 26 28 45 A4 20 |
| 2^7..2^31 | A B C D F G H I J K L M N O P Q R S T U V W X Y Z (no E) | A = 04 ... Z = 1D in alphabet order | the ASCII letter |
| 2^32..2^41 | N0 to N9 | 1 = 1E, 2 = 1F ... 9 = 26, **0 = 27** | the ASCII digit |
| 2^42..2^52 | F1 to F11 | 3A to 44 | 70 to 7A |
| 2^53..2^57 | CTRL SHIFT TAB ENTER ESC | 78 79 2B 28 29 | A2 A0 09 0D 1B |
| 2^58..2^63 | INSERT DELETE HOME END PAGE_UP PAGE_DOWN | 49 4C 4A 4D 4B 4E | 2D 2E 24 23 21 22 |
| 2^64..2^74 | MINUS EQUALS LEFT_BRACKET RIGHT_BRACKET BACKSLASH SEMICOLON QUOTE GRAVE COMMA PERIOD SLASH | 2D 2E 2F 30 31 33 34 35 36 37 38 | BD BB DB DD DC BA DE C0 BC BE BF |

Codes are hexadecimal: HID usages of page 0x07. The Windows codes were read on this PC with `MapVirtualKeyExW` for its layout 0409, US (*run*); the last row holds for that layout only (say so beside the table), the rest for any QWERTY layout. The mask of the last keys is wider than 64 bits. That is fine in Python and in its JSON (*run*), and nothing else reads masks; do not put masks into numpy arrays.

Left out on purpose, each addable later by appending one line and with no flash: F12 (it ends the run; a board F12 would stop the bot); Windows, Menu, Print Screen (they open windows and take the focus); Caps, Num and Scroll Lock (they stay switched after the run); Pause, Backspace, the number pad and the right-hand modifiers (nothing needs them). The board itself accepts all of 0x04 to 0x65; the ban on F12 is the PC's.

`CODE_BY_KEY: dict[Key, int]` in `protocol.py` is the table above. A key's *name* is its member name, except the digits: `"0"` to `"9"`, never `"N1"`.
- `key_from_name(name)`: `name.strip().upper()` looked up in the names. Unknown → `Failure("unknown key 'F12': F12 ends the run and cannot be used")` for F12, else `Failure("unknown key 'XY'")`. Upper or lower case both work, because a person may edit the profile file.
- `key_name(key)`: the reverse.
- `BOARD_PNP = (1, 0x02E5, 0x0000)`.
- `MoveKeys` exactly as in §4.11.
- `encode_play`: per step `changed = Key(prev ^ mask)`, `event = CODE_BY_KEY[changed] | (0x80 if mask & changed else 0)`. *Run:* a prototype gives the appendix's bytes for every PLAY vector and refuses every refused schedule under the expected rule.
- `transitions(steps)` keeps its result type; it needs no change (75 members times 16 steps).

### 2.4 Old and new board and PC

| Board | PC program | What happens | What the user reads |
|---|---|---|---|
| v2 | v2 | works | |
| **v1** | **v2** | The first PING is refused: `parse` returns BAD_VERSION, `onWrite` queues it, `loop` answers `01 83 seq 01` (*source* `Helix_BLE.ino`). No key can go out: PLAY and RELEASE_ALL are refused in the same way | `connect()` fails within about one connection interval plus the 10 ms queue wait, instead of after 5 s: "The board has older firmware (wire version 1); this Helix needs version 2. Flash the board: firmware/README.md, 'Flash session'." |
| v3 or later | v2 | the same | "The board has newer firmware (wire version 3) than this Helix (version 2). Update Helix." |
| v2 | v1 (every branch without this work, also `p1b-route-walking` that Hong starts today) | The board refuses each PING, the old program drops the answer. No key goes out | "session not ready: no PONG" after 5 s. Cannot be changed in the old program. Therefore the request to Hong before the flash says it (2.8) |

Changes in `protocol.py`: `Rejected` gets a last field `board_ver: int = VER`. `decode_notification` reads `(ver, kind, seq)`; when `kind == 0x83` and the length is 5 it returns `Rejected(seq, reason, ver)` whatever `ver` is; for every other kind `ver != VER` stays a `Failure`.

Changes in `link.py` (all on the loop thread, no new lock):
- `_Pending.takes` for `_PING`: `isinstance(msg, (Pong, Rejected))`.
- `_on_notify`, `Rejected` branch: if `msg.reason == RejectReason.BAD_VERSION`, set `self._refused_by_version = msg.board_ver` before resolving. The field is `None` at the start of every `_connect_once`.
- `_ready_wait`: after each `_ping_cmd`, if `self._refused_by_version is not None` return the sentence above at once. Other failures go on as today until `READY_TIMEOUT_S`.
- `_public_ping`, `_keepalive_ping`: a refused PING is `Failure(REJECTED)`. The keepalive counts it as a soft miss (the board answered the write), as any missing PONG; this cannot happen inside a session, because the version was proved at connect.
The refused PING logs the existing WARNING once per connect, since the wait ends at the first one. It carries no tag (ruled after the review B4-U2R): a PING is no key press, so the app must not say that one was refused. A refused PLAY or RELEASE_ALL keeps the tag `REFUSED`.

### 2.5 No key may stay down: release-all and lost link in every state

The executor keeps no key state. Each report carries the whole keyboard, so an all-zero report lifts everything whatever was down.

| State of the board | RELEASE_ALL arrives | Link lost |
|---|---|---|
| Idle | `runReleaseAll`: all-up report, retried up to about 31 ms, then DONE | nothing is down |
| PLAY queued, not started | `abortRequested` > 0 at dequeue: DONE status 3 with n = 0, nothing pressed; then the release's all-up | item dropped (`linkConnected` is false) |
| PLAY waiting for a step (also before step 0) | `waitUntil` returns false within about 1 ms; if the last sent report was not all-up, one all-up; DONE status 3; then the release's own retried all-up | `waitUntil` returns false; no report can go out; serial `DROP`; the queue goes on |
| PLAY sending a report | that report goes out, then as above | the notify is refused → next row |
| A report refused by NimBLE | all-up with retry, DONE status 1 with `fail_step`; the PC then sends one RELEASE_ALL (`_UNCERTAIN` in `input_layer.py`) | the same without effect. Whether Windows lifts the keys: O-B4-1 |
| PLAY finished, DONE on its way | all-up again, harmless | nothing is down |
| Queue full (4 waiting) | REJECTED 4, the count taken back. The PC never has more than one PLAY and the releases of two threads under way, each waiting for its answer | |

The only change to this logic is the test "is a key down": `sent > 0 && !proto::all_up(cmd.steps[sent - 1].report)` in place of `down != 0`. `sendKeyReport` takes `const uint8_t report[8]`; `sendAllUp` passes a `static const uint8_t ALL_UP[8] = {0}`. `waitUntil`, the counting of `abortRequested`, the retry and the order of the DONEs stay as they are, letter for letter.

- *The PC program dies in the middle of a schedule:* the board plays on and ends with all keys up, at most 10 s later. The schedule is closed by rule, so no watchdog is needed.
- *The link breaks while a key is down* (board reset, power, radio off): the board can send nothing, and Windows keeps the keys down (measured 2026-12-23 by the probe `link_loss_hold` of that day: left Alt and the right arrow stayed down in 5 of 5 trials, a `release_all()` after the reconnect did not lift them, one tap of each did). Every pending call returns `Failure(LINK_LOST)`; nothing is retried. The clean-up of the run then lifts the keys: 2.7a. **Until `link_loss_hold` (2.7) has passed through that repair there is no unattended in-game run.**
- *An old-version RELEASE_ALL on a v2 board* (or the reverse) is refused and does not cut anything. Harmless: the same mismatch refused the PLAY too.
- *Alt+Tab cut in the middle:* lifting Alt is what makes Windows bring the marked window to the front. After `switch_window` returned `ABORTED`, `NOTIFY_FAILED`, `ACK_TIMEOUT` or `LINK_LOST` nobody knows which window is in front. B6 must end the pass, not press on.
- *`release_all()` during the reaction wait* lifts nothing, because nothing has been sent yet. So `InputLayer` takes a last argument `stopped: Callable[[], bool] | None = None`. `_play` asks it directly before `self._link.play`, for every action, with or without a stimulus. True → `Failure(InputError.ABORTED)`: nothing is sent and the layer calls no `release_all`. `None` = as today. It is called on the thread that called the action; it must return at once and not raise (an `Event.is_set`). Whoever stops a run sets the flag first and calls `release_all()` second. One gap stays: the flag is set and the release is sent between the check and the send. So the run-end guards (`RouteWalker.run`, `FarmExtras`, also during `ready()`) go on repeating `release_all()` every 50 ms until the run thread has returned.

### 2.6 Identity

Set from the sketch, no library patch. Reason: `BleKeyboard::begin()` writes the PnP ID, then calls the virtual `onStarted(pServer)`, then starts the advertising (*source* `NimBleKeyboard.cpp`). The server hands out the characteristic: `pServer->getServiceByUUID(NimBLEUUID((uint16_t)0x180A))`, and on the result, after a null check, `->getCharacteristic(NimBLEUUID((uint16_t)0x2A50))`, the way `findHidInputReport` already finds the input report. (Bare numbers do not compile: "conversion from 'int' to 'const NimBLEUUID' is ambiguous". This form compiled, in the whole sketch, *run* by the review.) A patched library would be a second copy to keep and could be lost by a library update without anybody noticing.

- `protocol.h` gets `namespace identity { constexpr uint8_t PNP_SOURCE = 1; constexpr uint16_t PNP_VENDOR = 0x02E5, PNP_PRODUCT = 0x0000, PNP_VERSION = 0x0200; inline void pnp_id(uint8_t out[7]); }`. Bytes: source, vendor, product, version, each `u16` little-endian: **`01 e5 02 00 00 00 02`**. `PNP_VERSION` is the wire version as BCD, 2.0.0; it changes only with the wire version.
- `onStarted`, after the HID lookup: `setValue(pnp, 7)` on that characteristic; if the service or the characteristic is missing, print `ERROR PnP ID not found`.
- `setup()`, before `begin()`: `set_vendor_id(0x02E5)`, `set_product_id(0)`, `set_version(0x0200)`. So Apple's number is gone even if the lookup ever failed.
- The first boot line becomes `Starting NimBLE work! wire=2`. No new line: only the first 256 bytes of the boot output survive (`firmware/README.md`).

Every other identity text the library sends (*source* `NimBleKeyboard.cpp`, `NimBLEHIDDevice.cpp` 2.5.0):

| Text | Value | True? | Decision |
|---|---|---|---|
| Device name (advertising and GAP) | "Guiness" | our own name | stays; `link.py` finds the board by it |
| Manufacturer name, 0x2A29 | "Espressif" | maker of chip, radio and software stack; same company as the vendor number | stays |
| Appearance | 0x03C1 keyboard | yes | stays |
| HID information | HID 1.11, country 0 | yes | stays |
| Bluetooth address | the chip's own, 10:20:BA:... | yes | stays |
| Battery level | 100 | there is no battery; the HID profile demands the service and the value has no "none" | stays, it is no identity |

No model-number text is added: it would change the attribute table, which Windows keeps from the pairing, and nobody reads it.

**What Windows makes of it.** Today (*run*, `Get-PnpDevice`): `HID\{00001812-0000-1000-8000-00805F9B34FB}_DEV_VID&0205AC_PID&820A_REV&0210_1020BA4E2771&COL01\...`. The number after `VID&` is source (2 hex digits) and vendor (4). After the new pairing it must read `VID&0102E5_PID&0000_REV&0200`. Ids of this form (source 01, product 0000) are on the list of Microsoft's own Bluetooth HID driver (`..._Dev_VID&01000d_PID&0000_REV&0110`, https://www.runonpc.com/bluetooth-low-energy-gatt-compliant-hid-device-driver-downloads-update/, third-party listing, seen as a search result).
Windows reads the PnP ID when it pairs. Until the new pairing the flashed board works under the old ids, because the attribute table is the same [inference; step 4 of 2.8 shows it].
**For B6:** the raw-input device name is that id as a path, with `#` for `\`. It ends in the board's address without colons, so `SessionInfo.address` finds it before and after the change. Compare without regard to case. Prefer the address; `BOARD_PNP` (as `VID&%02X%04X_PID&%04X`) is the second way. No product code reads the old numbers (grep `05AC`, `820A` over `src`, `tools`, `tests`: none).

### 2.7 Harness: key table, blocked keys, two new probes

- `VK_BY_KEY` covers all 75 keys (2.3). **`BOT_VKS` stays the seven old keys**, written out as its own tuple. It is the list of keys the listener *swallows* (`should_block`); built from the whole table it would switch off the PC's keyboard for hours in every soak. `analyze.check_stuck_keys` keeps using `BOT_VKS`; the soak's mix stays as it is, because its draw order is pinned by a golden test.
- `should_block(vk, block, block_vks=BOT_VKS)`, `Listener(out_dir, block=True, foreground=None, block_vks=BOT_VKS)`, `start(out_dir, block=True, block_vks=BOT_VKS)`. `Probe` gets a field `block_vks` with the same default.
- **Probe `keys`** (about 1.5 min): taps each `Key` twice through `InputLayer.tap`, in table order, with `block_vks = frozenset(VK_BY_KEY.values())`, so nothing reaches any window. Passes when each tap gave exactly one down and one up of its `VK_BY_KEY` code and no other code came. A miss names the key, the expected and the seen code. By name only, because it switches off the whole keyboard while it runs, Ctrl+C included. It ends by itself; to stop it early, end its Python process from another shell (the hook goes with it).
- **Probe `link_loss_hold`** (5 counted trials, about 2 min, by name only). **It judges the run's own repair (2.7a): the same function, `lift_after_link_loss`, with the same limits.** **It swallows nothing: `block_vks = frozenset()`.** A swallowed key is never down for Windows, so nothing would have to be lifted. The test window in front takes the keys and ignores them.
  - `soak.wait_for_click`'s prompt says that the bot keys are blocked. That is not true for this probe; the text is the soak's too and stays. When a probe's `block_vks` is empty, `_run_probe` prints `This probe blocks no key.` before it calls `wait_for_click`.
  - Before the first trial the port is looked up once with `find_board_port()` (a lookup takes 2 to 3.4 s). `faults.reset_board` gets a keyword `port: str | None = None`; given, no lookup is made.
  - One trial: (1) `play_raw` holds Alt and Right for 6 s (one step's limit is 6.5535 s). (2) A second thread reads the probe's own `keys.jsonl` (the listener flushes it whenever its queue is empty) until both downs of this trial are in it, waits 1 s and calls `reset_board(stamps, port=...)`. If the hold ends first, it ends without a reset. It is joined as soon as the call has returned. (3) At once, as in a run, `lift_after_link_loss(ctx.link, ctx.layer, may_tap=<the test window is in front>)`; the reset may still be under way then. Afterwards at most 1 s in which the ups may reach the file. (4) The trial's row. (5) `link.close()`, `link.connect()`, as the soak does after a fault. A connect that fails ends the probe with `ProbeAbort`; then there is no report and so no proof.
  - A trial counts only if all of this holds: the call returned `LINK_LOST`; `launch_ns` and `injected_ns` are set; both keys have a down of this trial before `launch_ns`; neither has an up before `launch_ns`. Otherwise it is "not tested" and repeated, at most 3 repeats in the whole probe, then the probe fails.
  - **The probe's own clean-up** (`lift_held`; it proves nothing about a run): the probe's commands run in a `try/finally` that, whenever `keys.jsonl` shows a key of the hold with a down and no up, does `connect()` if there is no session, one `release_all()`, 1 s, and one tap of each key still down, only with the test window in front. If a key is still down after it, print and report `[review] link_loss_hold: still down: <key names>`.
  - **Verdict (the contract with B6b's `focus_check link-loss`).** PASS when in all 5 counted trials the repair tapped both keys, the board confirmed both taps and both keys were up when the repair was over, and no trial, counted or not, left a key down. A key that came up without the repair's tap, or only through the probe's clean-up, is a FAIL: it proves nothing about the next run. The verdict is a line of its own, printed and written to `report.txt` like every report line: exactly `link_loss_hold probe: PASS`, or `link_loss_hold probe: FAIL (<reason>)` (a FAIL also gives a `[review]` item). The line after it is `slowest up after LINK_LOST: <n> ms`: the longest time in any counted trial from the moment the call returned `LINK_LOST` to the last key up, **reconnecting included, so it is seconds, not milliseconds of Windows** (`none` if a key stayed down or no trial counted). `focus_check` reads both lines; do not change them.
  - `ProbeContext.command` raises `ProbeAbort` on a lost link, which would end the probe at its first reset. So `command` and `play_raw` get a keyword `link_loss_ok: bool = False`; with True a `LINK_LOST` outcome is returned (`NOT_CONNECTED` still raises). Only this probe passes True. The report runs on the closed folder, so each try writes one row to `link_loss.jsonl` there, also when the repair breaks off: `seq`, `launch_ns`, `injected_ns`, `lost_ns` (the call's return), `counted`, `not_tested`, `reset`, `repair` (`tapped`, `left`, `why`, or null: none ran), `still_down` (right after the repair).
- Both new names go into a new tuple `BY_NAME_ONLY = ("keys", "link_loss_hold")`, which `default_probes()` leaves out like `RUN_ALONE`; they may be combined with other probes. (`RUN_ALONE` itself forbids a combination, in `main`.) The help text of `--probes` names them.
- Both use the existing console question "Is MapleStory closed? y/n" unchanged (H60, H66), and only the board sends keys.
- **For B6 (M1):** start the listener with `block=False`. With blocking on, Alt never reaches Windows and Alt+Tab switches nothing.

### 2.7a The repair after a lost link: the one key a run sends after its end

`lift_after_link_loss(link, layer, *, stopped, may_tap, sleep) -> LinkRepair | None` in `src/input/link_repair.py`, a file of its own: the proof `link_loss` holds its sum, so any change there voids the proof and the probe has to pass again (B6b-4a-D2). Every run of `RunSession` (walk, rune, farm) calls it in its clean-up, right after `release_all`; the probe calls it too.
- **Which keys.** `InputLayer` notes the keys of each schedule before it is sent and strikes them off when the board has confirmed the schedule's end, or a `release_all()` asked for after `play()` had returned, or refused the schedule. `left_down()` = what is left once the link is lost; before that it is empty, whatever is down. So a key that was surely up is not tapped. After a lost link a release strikes nothing off.
- **What it does.** Connects again (tries until 30 s are over, `LIFT_LIMIT_S`; a pause of 1 s between two), one `release_all()`, 1 s (as measured), then one `tap` of each key: Alt, Ctrl and Shift first, because while one of them is down a tap of another key is a shortcut (Alt + F4 closes the game).
- **Limits, all in that one function.** Only after `LINK_LOST` with keys that may be down: never after a stop with the link alive. Never twice: the list is emptied before anything else, and the first tap that the board does not confirm is the last. No key when the board does not come back, none later than 30 s after the start. No key once a further stop has been asked for.
- **What ended the run does not matter** (F12, the Stop button, a person's touch, another player, the lost link itself). A stop means "take your hands off the keys"; a key that Windows holds is the bot's hand still on it: she walks or attacks on, and a person at the PC types with Alt held down. Without the repair, a stray touch at night would leave her walking until morning. The price is one short press of a key that is most likely down already.
- **A stop asked for while the repair runs ends it** (F12 or Stop pressed again, or for the first time after the link had ended the run): no tap after it. Who presses it is at the PC and can lift the keys by hand; the end line says which. Only a stop by somebody at this PC counts (`runtime.AT_THE_PC`: F12, Ctrl+C, the Stop button, closing the window, a click on the app); a watch that fires in those seconds (another player) does not end the repair and cuts none of its taps, because nobody is there to lift the keys by hand.
- **Keys that are left.** An error line and `stop.json` name them: "press and release each of them once on this PC's keyboard". `stop.json` gets the key `link_repair` in every run in which the repair had something to do.

### 2.8 Flash session: one list, one sitting

Everything before it is proven without the board. **Entry conditions:** U1 to U6, and B6b's unit 4a (`python -m src.farm.measure.focus_check`, steps 7a to 7d) with all it needs, merged and green on the branch that will drive the board, so that Hong is asked to close the game only once; the terminal is elevated (H174), because `focus_check windows` and `pass` refuse without it (exit 11); Hong has answered the request below *in this session* and said that MapleStory is closed (H66); the PC has had no input for 10 minutes and nobody uses it (H15). There is no program check for the game: the `Get-Process ... maple` step in `firmware/README.md` lists the running programs, which H56 rules out, and it is removed in U3.
The PC is unlocked and will not sleep or lock during the sitting. Each probe, the soak, `focus_check windows` and `focus_check pass` open their own test windows, and an agent's window does not come to the front by itself. The request below asks Hong whether the agent may bring it to the front. With his word the agent does so as soon as it appears, by the window handle that the tool's own listener holds (`Listener.sink_hwnd`; then minimise, restore, `SetForegroundWindow`; no key is made by software), as `probe --run-sheet`, step 1, says. Never look the window up among the running programs or windows (H56). For `focus_check` it is raised by the handle that the tool prints ("Its window handle is <n>"), never by its title and without a look at the list of processes: the stand-in of `pass` is titled MapleStory (H56). Any window of the tool will do, the tool then brings up the right one. Without his word he clicks each window once. If the window is not in front after 120 s the tool stops with exit 3 (a probe, `focus_check`) or 1 (the soak) and has sent nothing: run that step once more, then stop. Run the probes of one step in one call, as the table gives them, so that the MapleStory question comes once; each probe still opens a new window. `focus_check` asks it once in each of the steps 7b, 7c and 7d; the agent answers `y` on the same word of Hong.
Steps 7b, 7d and 8 last longer than the 10 minutes an agent's shell allows in the foreground: run every step with a test window in the background and give the answer with it, `printf 'y\n' | "$PY" -m ...` (only on Hong's word, as above).

**The request to Hong, before the flash, in one go:**
> Please close MapleStory and tell me here when it is closed. Leave the PC on and unlocked, and do not use it until I write that I am finished. I will put new firmware on the board and test it. This takes about two hours; the longest part is a key test of 45 minutes at the end. Once, about 50 minutes after the start, I will ask you to come to the PC for half a minute: you move the mouse, press one letter, one volume key and F12, each when the window on the screen says so, and then leave the PC alone again. This shows that the bot stops when somebody touches the PC. From then on the board works only with the new version of Helix. If you start Helix from the main folder, it will say that it gets no answer from the board ("no PONG"), until that folder is updated. You do not need to repair anything when you see that.
>
> Yellow test windows will open during the test, each for some seconds to 45 minutes. Please also write whether I may bring them to the front myself. If not, please click each one once when it appears.

`REPO`, `PY`, `CLI`, `ESPTOOL`, `FQBN`, `PORT` as in the README.

| # | Step | Expected | If not |
|---|---|---|---|
| 0 | Before the sitting, no board: compile the new sketch to `firmware/build/v2`, and the sketch of the last v1 commit (a `git worktree` of it) to `firmware/build/v1` | two `Helix_BLE.ino.bin` | no sitting |
| 1 | `BleLink().connect()` with the **new** program against the **old** board | the sentence of 2.4 with "wire version 1", in under 2 s after the connection | stop; repair U2 |
| 1b | Delete the three proofs: `rm -f C:/Users/Qing_programming/Desktop/helix-claude-clone/data/farm/m1.json C:/Users/Qing_programming/Desktop/helix-claude-clone/data/farm/m2.json C:/Users/Qing_programming/Desktop/helix-claude-clone/data/farm/link_loss.json` (`STATE_DIR` of B6a, always the main checkout) | none of the three is there | do not flash: an old proof would allow unattended runs on firmware nobody has tested |
| 2 | Look the port up; flash the ready image `v2` and verify it (commands below the table) | `digest matched` | flash again once; else flash `v1`, stop |
| 3 | Boot capture | `Starting NimBLE work! wire=2`, `HID input report found`, `BONDS=1`, no `ERROR` | flash `v1`, stop |
| 4 | `connect()`, still under the old pairing | PONG bonded, encrypted, subscribed | go to step 6; the pairing is renewed anyway |
| 5 | `probe --probes keys,delivery,release_mid_hold,release_ordering` | exit 0; `keys` and `delivery` say PASS; no `[review]` line (the two release probes have no PASS line) | wrong key: U1's table; anything else: flash `v1`, stop. The pairing is still untouched, so this is the last point with a cheap way back |
| 6 | Pair again: script below, then reset the board, then `connect()` | keyboard entry present; ids contain `VID&0102E5_PID&0000_REV&0200`; PnP bytes `01e50200000002`; `connect()` succeeds | see "Pairing fails" |
| 7 | Only when 7a listens: `probe --probes delivery,link_loss_hold --run <a name never used>` | both PASS; keep the run folder, step 7a reads its report within the hour | `link_loss_hold` FAIL: the run's own repair (2.7a) did not lift the keys: report it to the orchestrator, no unattended in-game run; let 7a end (it answers exit 1, and no older proof is left), then go on with step 7b. Not if the report or the probe's printed lines say `still down` (a probe that aborted has no report): then stop here: let 7a end, or end it, and tell Hong "Please press and release the left Alt key and the right arrow key once each, on the PC's own keyboard." (That this lifts them is expected, not tested.) `delivery` FAIL: flash `v1`, stop |
| 7a | **Started BEFORE step 7**, in the background, from a shell of its own: `focus_check link-loss --report data/probe/<run of step 7>/link_loss_hold/report.txt` (sends nothing; it listens for a person while the probe cuts the link, then reads the report and ends by itself). When it says "Listening", start step 7 with `--run <run of step 7>`, a name never used before, also when step 7 is done again: with an old name it refuses, exit 1. Nobody touches the PC until it has ended. The probe aborted, so no report comes: end it with Ctrl+C. Steps 7 and 7a run from the same checkout: the proof holds the sum of `src/input/link_repair.py` of the checkout in which 7a runs. | exit 0; `link_loss.json` is there. After a FAIL or without a report: exit 1, and `link_loss.json` is gone | read the report's verdict line by eye: FAIL → as in step 7; PASS but refused → its text says whether the watch heard a person (repeat 7a and 7 once, hands off) or nothing at all; else a fault of the command, report it. No unattended in-game run until it is written |
| 7b | `focus_check windows` (M1, about 15 minutes, 10 of them without a key) | exit 0; the part `windows` in `m1.json` | run it once more when it says "close some windows" (only Hong can close his: ask him in step 7c, then run it after that) or exit 3; else keep the output, report it, go on. No unattended in-game run until it has passed in a later sitting. If it says that Windows does not list the board under its own name: the pairing of step 6 is not right: go back to step 6 once, then do 1b, 7 and 7a again, because a new pairing makes the proof of step 7 void |
| 7c | Write to Hong that he is needed now for half a minute; when he answers that he is at the PC: `focus_check windows --person`. Afterwards ask him to leave the mouse and keyboard alone, and go on only when he has answered | exit 0; the part `person` in `m1.json` | once more while he is there; else report it, go on. If he does not come within 15 minutes: do 7d and 8 first and 7c after step 8, never during it |
| 7d | `focus_check pass --pictures C:/Users/Qing_programming/Desktop/helix-claude-clone/data/farm/pictures/20261223-134625-patch-check/pictures` (first part of M2, about 12 minutes; the pictures may be any recording of `record_game` that shows the game free) | exit 0; the part `pass` in `m2.json` | once more; else keep the output, report it, go on. No unattended in-game run until it has passed in a later sitting |
| 7e | With the game open again, any time: `focus_check title --active <recording in which she moves by keys> --inactive <recording made while a terminal had the keyboard>` (pictures only, no key, no question) | exit 0; the part `title` in `m2.json` | never soften the rule: no unattended start, report the output |
| 8 | Nobody touches the PC from here to the end of the step: a key of a person, or a click that takes the focus from the test window, fails it. A soak of 3,200 commands with a given seed, about 45 minutes (`soak --commands 3200 --seed 1`), then `analyze` and `realism`. Fewer commands are refused or cannot pass: `realism` needs 1,000 samples of each judged type, which takes 2,800 to 2,950 commands | both exit 0. Known (2026-12-24): `analyze` ends with 1 by its check "Connection drops" alone, because it wants 2 h without a drop and this soak lasts 0.7 h; every other check must pass | compare with `data/soak/v3-1`, the last long version 1 soak, before judging |
| 9 | Write the date, the ids and the results into `firmware/README.md` "Board identity"; tell Hong that the sitting is over and he can use the PC again | | |

New firmware makes the proofs of the old one void, so step 1b comes before **every** flash, also of `v1` and also outside this sitting (U3 puts it into the README's flash section). They come back only through B6b's `focus_check`: `link-loss` (step 7a), `windows` and `windows --person` (M1, steps 7b and 7c), `pass` (first part of M2, step 7d), and `title` (second part of M2, from recordings, at any time, no board and no question). Each of them first deletes its own old proof, so a repeat that fails leaves none. `person` and `title` also become void when the code they were made with changes (B6b 1.3), so `src/farm/human_input.py` is finished and merged before the sitting, or Hong has to come again. The steps 7a to 7d come after the pairing, because the watch for a person knows the board by its new ids, and before the soak, because Hong's hands on the PC would fail it. If step 8 ends with flashing `v1`, step 1b comes first and they are done again after the next flash.

Flash a ready image: `"$CLI" upload -b "$FQBN" -p "$PORT" --input-dir "$REPO/firmware/build/v2"` (or `v1`); then `"$ESPTOOL" --port "$PORT" verify-flash 0x10000 "$REPO/firmware/build/v2/Helix_BLE.ino.bin"` (or `v1`). `--input-dir` is in `arduino-cli upload --help`; the upload itself was not run.

```python
# firmware/pair_board.py  (U3; run: "$PY" firmware/pair_board.py ; sends no key)
import asyncio
from bleak import BleakClient, BleakScanner
from bleak.exc import BleakDeviceNotFoundError
ADDR, PNP = "10:20:BA:4E:27:71", "00002a50-0000-1000-8000-00805f9b34fb"
async def main() -> None:
    try:
        await BleakClient(ADDR).unpair()      # Windows forgets the board and disconnects it
    except BleakDeviceNotFoundError:
        print("Windows does not know the board: nothing to unpair")   # a second run after a failed pairing
    await asyncio.sleep(3)
    device = await BleakScanner.find_device_by_address(ADDR, timeout=20)
    if device is None:
        raise SystemExit("board not found after unpairing; reset the board and run this again")
    async with BleakClient(device, pair=True, timeout=30, winrt={"use_cached_services": False}) as c:
        print("connected", c.is_connected, "PnP", (await c.read_gatt_char(PNP)).hex())
asyncio.run(main())
```
The calls are those of the README's pairing section, which worked on 2026-10-22; the scan in between, the `except` and the PnP read are new and not run. If Windows refuses the PnP read, the ids of the device entry are the proof.

*Pairing fails* (the script errors, or no keyboard entry after the reset): 1. reset the board, run the script again (it goes on when Windows no longer knows the board). 2. Radio off and on (`faults.bluetooth_off_on`), run it again. 3. Stop, status "board needs a person": pairing in the Windows settings is the only way left, and a person must do it. Flashing `v1` does not repair a lost pairing.
*Undo of the whole:* flash `firmware/build/v1`; the pairing stays valid. The old ids come back only with another new pairing. After flashing `v1`, only programs with wire version 1 reach the board (the version in the main folder); `p2-bot` has no board until `v2` is on it again. If the sitting ends on `v1`, tell Hong that the Helix in the main folder works as before.
**Consequence for the order of work:** between the merge of U1 and step 2, `p2-bot` cannot talk to the board, and after step 2 only it can. So everything that needs the board from `p2-bot` waits for this sitting (M1 and the first part of M2 are steps 7b to 7d of it; M4 and all in-game steps come after it), and the request above is one item of the single request to Hong (§6 of the design). Unattended in-game runs wait longer: until steps 7 to 7d have passed and `title` has been written.

### 2.9 `SimLink`: which move is it

`play` turns the steps into **presses**: `(key, down at tick, step index, up tick)`, in the order of the downs; a schedule that `BleLink` does not send (too long, or against the shape rules of 2.2) gets the same Failure (`TOO_LONG` or `REJECTED`), and no time passes. J, T, U = `keys.jump`, `keys.teleport`, `keys.up`; an entry that is `None` matches nothing.

| Presses, exactly these and in this order | Move |
|---|---|
| one arrow | `world.walk(arrow, held_ms, t_end)` |
| one arrow, T while the arrow is down | `world.teleport(arrow, t_end)` |
| DOWN, J while DOWN is down | `world.drop(t_end)` |
| LEFT or RIGHT, J while it is down | `world.jump_off(arrow, t_end)` |
| J alone | `world.nothing(t_end)`: a jump on the spot lands where it started |
| anything else **with** J, T or U in it | `raise UnknownMove("no simulated move for the keys RIGHT, ALT, ALT")`, names by `key_name` in press order. This is the air jump, which today becomes a 4 px `jump_off` |
| anything else **without** them | `world.nothing(t_end)`, then `on_other(tuple of keys in press order, t_end)` if given. A cast, a potion, a rune's arrows, Alt+Tab under a class whose jump key is not Alt |

`UnknownMove(Exception)` lives in `sim/link.py`. It is raised, not returned: a `Failure` would look like a link fault and the walker would try again. `switch_window` in a simulated run with J = ALT raises it too, on purpose; B6 tests the focus pass with a fake link, not with `SimLink`.
`fail_next`, the clock, the seq counter, `release_all`, `SimPositionSource` and every random draw stay as they are, so both simulator runs of `CLAUDE.md` must print the same numbers as before.

### 2.10 A class that is not Kanna, and what it would add

Nothing above names a class; the defaults of `MoveKeys` are only today's keys. A Hero (§4.12): profile gives `MoveKeys(jump=Key.ALT, teleport=None)`. Walking, `drop`, `jump_off`, `cast` and runes work at once. Later, one unit adds his air jump:
- `actions.air_jump(model, direction, jump)`: arrow down, J down, J up, J down, J up, arrow up. 6 steps, two presses of one key, all within the rules of 2.2. `InputLayer.air_jump(direction, stimulus_ns=None)`.
- one new row in the table of 2.9 and its arc in `SimWorld`.
- **No change to the wire, the firmware, the vectors' format or the board.** The same for an up jump with a key of its own (`MoveKeys.up`).

A call of `teleport()` with `teleport=None` cannot be built: `Failure(TOO_LONG)` before any wait and one log line "nothing sent: this class has no teleport key". B10's side rule never asks for it.

### 2.11 Actions

`actions.py` stays pure. `teleport(model, direction, key=Key.E)`, `drop(model, jump=Key.ALT)`, `jump(model, key=Key.ALT)`, `jump_off(model, direction, jump=Key.ALT)`; `InputLayer` passes the keys of its `MoveKeys`. Draw order and names of the plans stay, so seeded tests and the simulator do not move.

**`cast(model, key, hold_with=None, hold_ms=None) -> Result[Plan, str]`**, plan name "cast".
- Without `hold_with`: `key` down, up after the hold. Steps 2.
- With `hold_with`: as `_chord_plan`: `hold_with` down · CHORD_OFFSET (median 25, 8 to 100 ms) · `key` down · hold · `key` up · RELEASE_LAG (0 to 60 ms) · `hold_with` up. Steps 4.
- The hold is a HOLD draw (mean 116, 60 to 250 ms), or exactly `hold_ms` if given; then no draw and no `Sample` for it. A caller that wants a given hold to vary draws it itself. Nobody uses `hold_ms` in phase 1.
- Failures: `key` or `hold_with` is not one key; **`hold_with` is not an arrow** (§4.11 names only arrows. This also keeps Alt+F4, which closes the game, and Ctrl+Esc, which opens the Start menu, out of reach whatever keys a profile has); `key` is an arrow equal to `hold_with`; `hold_ms` not finite or not above 0; the per-step limit of 6.5535 s.

**`switch_window(model, n) -> Result[Plan, str]`**, plan name "switch_window", 1 <= n <= 7, else a Failure.
- Alt down · CHORD_OFFSET · Tab down · per Tab a HOLD, from down to down a GAP (60 + lognormal, 60 to 1000 ms) · last Tab up · RELEASE_LAG · Alt up. Steps 2 + 2n, 16 at n = 7.
- A Tab still held 15 ms before the next one is lifted early (`CLIP_MARGIN_100US`, HOLD_CLIPPED), the rule `sequence` has. Always the last step is Alt up with Tab up before it.
- Draw order: chord offset, hold 1, gap 1, hold 2, ... hold n, release lag. Samples as in `_chord_plan` and `sequence`, so `realism` can read it.
- *Run*, 20 000 draws each, all valid: n = 1 median 172 ms, longest 330; n = 3: 592, 1445; n = 7: 1469, 2664. Far below the 10 s limit; the pass of §5 with n = 1 to 7 plus 0.5 s pauses needs about 9 s of its 20 s.
- `Key.ALT` and `Key.TAB` are fixed here: they are Windows' keys, not the class's.

`InputLayer._act_checked`: every builder Failure becomes `Failure(InputError.TOO_LONG)` as today, before any wait, and now also `log.error("nothing sent: %s", ...)` with the builder's sentence, because "TOO_LONG" alone tells nobody what was wrong (H151). `cast` and `switch_window` go through it. No new `InputError`.

`_play` begins with `if self._stopped is not None and self._stopped(): return Failure(InputError.ABORTED)`. The comment at `_UNCERTAIN` becomes "ABORTED means a release already ran, or nothing was sent because the run is stopping".

## 3. Traps

| Where | Trap |
|---|---|
| `vk_codes.BOT_VKS` | is the *block* list of the keyboard hook, not "keys the bot can press" (2.7) |
| `tests/input/test_analyze.py`, `test_realism.py` | build `{k: VK_BY_KEY[k] for k in Key}` at import: a new `Key` without a Windows code breaks the whole file. So the table grows in U1, with `Key` |
| `tests/input/test_firmware_constants.py` | reads `protocol.h` as text: every `constexpr` declaration must be plain integers, names, `+` and `*`. No `<<`, no casts, no braces there |
| `firmware/test/test_protocol.cpp`, `num()` | integers only; its JSON numbers are 64 bit. Masks must not go into `vectors.json`; the vectors carry wire codes |
| `Helix_BLE.ino`, `onWrite` | runs `parse` on the Bluetooth task as well; whatever `parse` costs, it costs there. No printing, no waiting |
| `Helix_BLE.ino`, `abortRequested` | counted before the enqueue, taken back once at dequeue. Two earlier versions were wrong (`docs/decisions.md`, PA-rev6b, PA-rev6c). Do not touch it |
| `Helix_BLE.ino`, address print in `loop` | prints the keyboard object's address as a number, no identity; leave it |
| `BleLink._pending`, `takes` | an answer nobody "takes" is dropped with a DEBUG line only. A PING that is refused was invisible for that reason |
| `src/route_view/model.py`, `_cap` | shows `key.name`; a move key that is a digit would read "N1". B10 (viewer texts) should use `key_name` |
| `InputLayer.sequence` | keys overlap, so Alt followed by F4 in one sequence would close the game. Nobody passes Alt today except a test; callers must keep to arrows and letters |
| `firmware/README.md` | "check that MapleStory is not running" lists the programs, against H56; removed in U3 |
| `arduino-cli monitor` | with its defaults it restarts the board when it closes: always `dtr=off,rts=off` |
| esptool and monitor | one program at a time on the port |

## 4. Build plan

Order: **U1 first, alone.** Then U2, U3, U4, U5 and U6 at the same time (no file is in two of them; `firmware/README.md` belongs to U3 and `src/input/CLAUDE.md` to U4). Then one merge check. Then U7 on Hong's word. Every unit ends with `python tools/check.py --full` green; tests first, each seen to fail. No unit but U7 touches the board or sends a key; no unit builds a real `BleLink`.

### U1. Keys and wire version 2 on both sides. Subtle (firmware). ~95k tokens
*Files:* `src/input/protocol.py`, `src/input/harness/vk_codes.py`, `firmware/Helix_BLE/protocol.h`, `firmware/Helix_BLE/Helix_BLE.ino` (only `sendKeyReport`, `sendAllUp`, `runPlay`, the boot line), `firmware/test/vectors.json`, `firmware/test/test_protocol.cpp`, `tests/input/test_protocol.py`, `test_firmware_constants.py`, `test_vk_codes.py`, and where the new `Key` breaks them `test_listener.py`, `test_link.py`; `tests/CLAUDE.md` and the root `CLAUDE.md` (13 skips).
*Interfaces:* 2.1 to 2.3, `namespace identity` with its constants (used by U3), `MoveKeys` and `BOARD_PNP` (for the siblings), `Rejected.board_ver`.
*Tests first:*
- Replace `vectors.json` by the appendix. In C++ the check of a PLAY compares `steps[k].t_us` and `steps[k].report` with `reports`. Fails before: version and missing `report`.
- Python `to_steps` turns `[delta, code, down]` into masks with the reverse of `CODE_BY_KEY`; `test_reject_vector_steps_match_its_frame` packs `delta, code | 0x80 if down`; `classify` tests `kind` before `pc_only`; `board_only` vectors get only the frame check. 57 vectors; **13** wire-only skips instead of 10 (also in `tests/CLAUDE.md` and the root `CLAUDE.md`).
- `test_every_key_has_one_code_and_one_name`: `CODE_BY_KEY` covers `Key` with no code twice; `key_from_name(key_name(k)) == k` for all; `"q"` works; `"N1"`, `"F12"`, `""` fail, F12 with its reason.
- `test_the_seven_old_keys_keep_their_bits`: the dict of old names to 1..64, and `Key.A == 128`.
- `test_seventh_key_is_refused` and `test_unknown_bit_is_refused` on `validate_schedule`; `test_a_rejected_answer_of_any_version_decodes`, and an ACCEPTED of version 1 does not.
- `test_only_the_seven_old_keys_are_swallowed`: `BOT_VKS` equals the seven codes while `VK_BY_KEY` has 75.
- `test_firmware_constants`: `MOD_MIN`, `CODE_MIN`, `CODE_MAX`, `DOWN_BIT` against the PC's `CODE_BY_KEY` range; `BOARD_PNP == (PNP_SOURCE, PNP_VENDOR, PNP_PRODUCT)`; C++ check of `pnp_id` = `01e50200000002`.
*Done means:* g++ test prints ALL PASS; the sketch **compiles** with `arduino-cli compile` (no `-u`); grep finds no `mask_to_report` and no "protocol v1" left in the touched files.
*Review:* one firmware reader compares `runPlay` with 2.5 row by row; `waitUntil`, the queue and `abortRequested` must have no diff.

### U2. The link names an old or newer board. Subtle (loop thread). ~60k
*Files:* `src/input/link.py`, `tests/input/test_link.py`, `tests/route/test_session.py`.
*Tests first* (with the fake client of that file; its fake board answers `REJECTED` with version 1): `test_connect_names_a_board_of_an_older_version` (Failure text has "version 1" and "version 2", returned in under 0.5 s on a real clock, today 5 s and "no PONG"); `..._newer_version`; `test_a_refusal_for_another_reason_waits_on` (reason 4, then a PONG: connects); `test_reconnect_forgets_the_refusal`; `test_play_refused_by_version_is_rejected_and_not_released` (REJECTED is not in `_UNCERTAIN`).
*Done means:* also the session's connect failure line shows the sentence unchanged (`tests/route/test_session.py`, one case with a failing `connect`).

### U3. Identity and flash papers. Firmware, small. ~50k
*Files:* `firmware/Helix_BLE/Helix_BLE.ino` (`setup`, `onStarted`), `firmware/pair_board.py` (new), `firmware/README.md` (identity table, protocol section, 2.8 as "Flash session" with the commands for a ready image, the program check removed, the undo image), `firmware/CLAUDE.md`, `tests/input/test_firmware_identity.py` (new).
*Tests first:* the sketch text calls the three setters with the `identity::` constants before `bleKeyboard.begin()`, and `setValue` on 0x2A50 inside `onStarted`; the README holds no `Get-Process`; `pair_board.py` parses and its address equals the README's (it is never run by a test).
*Done means:* both images of step 0 compile; compile sizes noted. *Only on the board:* the ids after pairing (2.8, step 6).

### U4. `MoveKeys` in the actions, `cast`, `switch_window`, `stopped`. ~75k
*Files:* `src/input/actions.py`, `input_layer.py`, `src/input/CLAUDE.md`, `tests/input/test_actions.py`, `test_input_layer.py`.
*Tests first:* `test_default_keys_give_todays_plans` (seeded plans of all old actions, recorded before the change, stay equal); `test_moves_use_the_keys_of_the_class` (jump = C, teleport = V); `test_teleport_without_a_key_sends_nothing`; `test_cast_*` (2 steps; 4 steps in order; given hold exact and without sample; the refusals of 2.11, one case each, with Alt + F4 by name); `test_switch_window_*` (n = 1, 3, 7: step order, Alt down first and up last, never two Tabs down; n = 0 and 8 refused; 2000 seeded draws all pass `validate_schedule` and stay under 10 s); `test_a_refused_build_says_why` (one ERROR record with the sentence).
For `stopped` (2.5, 2.11): `test_a_stop_during_the_reaction_wait_sends_nothing` (the patched `_sleep` sets the flag: `Failure(ABORTED)`, `FakeLink.calls == []`); `test_a_stop_is_seen_without_a_stimulus` (`cast` and `switch_window`); `test_stopped_is_asked_after_the_wait` (order of events: sleep, stopped, play); `test_without_stopped_nothing_changes`.
*Done means:* the old seeded tests unchanged; the plans of `cast` and `switch_window` pass `realism`'s per-interval check on made-up perfect key events (as `test_realism.py` does for the others).

### U5. `SimLink` by presses, strict. ~65k
*Files:* `src/route/sim/link.py`, `tests/route/test_sim_link.py`, `src/route/CLAUDE.md` (its `SimLink` lines only).
*Tests first:* `test_an_air_jump_is_refused_by_name` (today: a 4 px `jump_off`); each row of 2.9 with default and with other `MoveKeys`; `test_a_cast_reaches_on_other_with_its_keys_and_end`; `test_teleport_key_none_matches_nothing`. Tests that change by design: `test_tap_and_jump_move_nothing[tap_e]`, the first use of `tap(Key.E)` in `test_play_report_stamps_and_seq` (use SPACE), the Alt or E cases of `test_schedules_that_break_a_decoding_rule_are_nothing`, `world2` of `test_same_tick_chord_...`: these now raise.
*Done means:* both `python -m src.route.sim.run` commands of the root `CLAUDE.md` print the same lines as before the change (compare the output files).

### U6. Harness: block list as a parameter, probes `keys` and `link_loss_hold`. Subtle (keyboard hook, sends keys when run). ~100k
*Files:* `src/input/harness/listener.py`, `probe.py`, `faults.py` (the `port` keyword of `reset_board`); `tests/input/test_listener.py`, `test_probe.py`, `test_faults.py`.
*Interfaces:* 2.7. Both new names go into `BY_NAME_ONLY`, so a run without `--probes` stays as it was; the helper that starts the listener for one probe passes the probe's `block_vks`. In `probe.run_sheet`, "(unattended runs only with Hong's explicit go, as H13; ..." becomes "(unattended runs under H15; ...", because H15 came later and generalises H13; `test_probe.py` checks that text word for word and changes with it.
*Tests first:* `should_block` with a given set; the default still equals the seven; `keys` issues every key exactly twice; its report fails and names the key for a wrong code, a missing up, an extra code; `test_by_name_probes_are_not_in_the_default_run_and_may_be_combined`; `test_reset_board_with_a_port_makes_no_lookup`; `test_a_lost_link_still_ends_every_other_probe` (`link_loss_ok` False); for `link_loss_hold`'s report on written-out logs: all keys up before the reset line (PASS, the slowest time), a key that stays down (FAIL, with the repair that worked), `test_a_hold_that_ended_before_the_reset_is_not_tested`, `test_no_down_seen_is_not_tested` (an empty `keys.jsonl`: no reset, no PASS), `test_an_up_after_the_reset_line_is_a_fail`, `test_link_loss_hold_swallows_nothing`, `test_a_probe_that_ends_with_a_key_down_connects_and_repairs` (an error raised between the lost link and the repair), `test_a_probe_that_blocks_no_key_says_so_before_the_start_wait`, and both fixed lines word for word, in `report.txt` and on the console (B6b reads the verdict line). `soak.maple_check`, `_read_answer` and `_check_processes` are not moved or renamed.
*Done means:* all with fakes. *Only on the board:* 2.8, steps 5 and 7.

### U7. The flash session. Live, one agent, no code. ~60k
2.8 as written. Needs Hong's answer to the request in 2.8; until then the bot's other units go on with fakes. Deliver: the results table, the raw logs in `data/`, the README's identity table. If a step fails twice, stop at the listed way back and report.

## 5. Open facts

| Id | Fact | Settled by | Until then |
|---|---|---|---|
| O-B4-1 | Does Windows lift a key that was down when the board vanished? | **Answered 2026-12-23: no** (5 of 5 trials; `release_all()` after the reconnect does not lift it, one tap does) | The repair of 2.7a is built (B4-U8). It is proven when `link_loss_hold` passes through it, 2.8 step 7; until then no unattended in-game run |
| O-B4-2 | Windows shows `VID&0102E5_PID&0000_REV&0200` and still installs the keyboard | 2.8 step 6 | expected from the form of today's id and the Microsoft driver's list. If Windows refuses it: flash `v1`'s identity lines back (three lines), report; D6 then needs a ruling |
| O-B4-3 | Every key arrives as its Windows code | `probe keys` | table read from this PC's layout |
| O-B4-4 | Does the 64-byte larger `Command` or `parse` on the Bluetooth task change timing | `delivery`, soak and `realism` against `data/soak/v3-1` | expected no: the work per step in the time-critical loop gets smaller |
| O-B4-5 | Order, minimised windows, time of a switch by Alt+Tab | M1 (B6) | B6's stand-in |

Not done here, on purpose: no wire command to ask for the version (the refusal already names it); no board watchdog (schedules are closed); no numeric keypad or media keys; no change of link time-outs.

## Proposed shared changes

One, accepted: `InputLayer.__init__` gets the last argument `stopped` (P1 of B2a; 2.5). Otherwise none to a name, type or meaning. Three clarifications for the comments in §4.11, which this file already follows:
1. `Key`: "the rest of an ordinary keyboard" = the 75 members of 2.3; without F12, Windows, Menu, the lock keys, Print Screen, Pause, Backspace, number pad and right-hand modifiers.
2. `InputLayer.cast`: `hold_with` is an arrow or `None`; anything else is a `Failure`. A given `hold_ms` is kept exactly.
3. `SimLink` raises `UnknownMove` for the "error that lists the keys" of §4.4.

## Appendix: `firmware/test/vectors.json`, version 2

Complete file, 57 entries. `steps` = `[delta_100us, wire code, down]`; `reports` = the HID report after each step. `board_only`: the PC has no name for a code in it, only the frame check runs there. `pc_only`: the C++ test skips it. *Run:* all 41 command entries through the C++ parser of 2.2, all 22 schedules the PC can express through a prototype of `encode_play` and `validate_schedule` (the 65 536 case is caught by the existing per-step check, which the prototype left out). Take it out of this file by script, do not retype it.

```json
[
  {"name": "play_tap_e", "hex": "0201010002000088200308", "expect": {"ver": 2, "op": 1, "seq": 1, "n": 2, "steps": [[0, 8, 1], [800, 8, 0]], "reports": ["0000080000000000", "0000000000000000"]}},
  {"name": "play_teleport_left", "hex": "02010200040000d02c0188200308c80050", "expect": {"ver": 2, "op": 1, "seq": 2, "n": 4, "steps": [[0, 80, 1], [300, 8, 1], [800, 8, 0], [200, 80, 0]], "reports": ["0000500000000000", "0000500800000000", "0000500000000000", "0000000000000000"]}},
  {"name": "play_drop", "hex": "02010300040000d12c01fa20037ac80051", "expect": {"ver": 2, "op": 1, "seq": 3, "n": 4, "steps": [[0, 81, 1], [300, 122, 1], [800, 122, 0], [200, 81, 0]], "reports": ["0000510000000000", "0400510000000000", "0000510000000000", "0000000000000000"]}},
  {"name": "play_16_steps_max_seq_ffff", "hex": "0201ffff106400d09600506400cf96004f6400d29600526400d19600516400889600086400fa96007a6400ac96002c640088960008", "expect": {"ver": 2, "op": 1, "seq": 65535, "n": 16, "steps": [[100, 80, 1], [150, 80, 0], [100, 79, 1], [150, 79, 0], [100, 82, 1], [150, 82, 0], [100, 81, 1], [150, 81, 0], [100, 8, 1], [150, 8, 0], [100, 122, 1], [150, 122, 0], [100, 44, 1], [150, 44, 0], [100, 8, 1], [150, 8, 0]], "reports": ["0000500000000000", "0000000000000000", "00004f0000000000", "0000000000000000", "0000520000000000", "0000000000000000", "0000510000000000", "0000000000000000", "0000080000000000", "0000000000000000", "0400000000000000", "0000000000000000", "00002c0000000000", "0000000000000000", "0000080000000000", "0000000000000000"]}},
  {"name": "play_walk_step_delta_65535", "hex": "02013412020000cfffff4f", "expect": {"ver": 2, "op": 1, "seq": 4660, "n": 2, "steps": [[0, 79, 1], [65535, 79, 0]], "reports": ["00004f0000000000", "0000000000000000"]}},
  {"name": "play_sum_delta_100000_inclusive", "hex": "0201000102a186d0ffff50", "expect": {"ver": 2, "op": 1, "seq": 256, "n": 2, "steps": [[34465, 80, 1], [65535, 80, 0]], "reports": ["0000500000000000", "0000000000000000"]}},
  {"name": "play_tap_q", "hex": "0201100002000094880414", "expect": {"ver": 2, "op": 1, "seq": 16, "n": 2, "steps": [[0, 20, 1], [1160, 20, 0]], "reports": ["0000140000000000", "0000000000000000"]}},
  {"name": "play_cast_ctrl_with_left", "hex": "02011100040000d0fa00f88804782c0150", "expect": {"ver": 2, "op": 1, "seq": 17, "n": 4, "steps": [[0, 80, 1], [250, 120, 1], [1160, 120, 0], [300, 80, 0]], "reports": ["0000500000000000", "0100500000000000", "0000500000000000", "0000000000000000"]}},
  {"name": "play_alt_tab_n1", "hex": "02011200040000fafa00ab88042b2c017a", "expect": {"ver": 2, "op": 1, "seq": 18, "n": 4, "steps": [[0, 122, 1], [250, 43, 1], [1160, 43, 0], [300, 122, 0]], "reports": ["0400000000000000", "04002b0000000000", "0400000000000000", "0000000000000000"]}},
  {"name": "play_alt_tab_n7", "hex": "02011300100000fafa00ab88042be803ab88042be803ab88042be803ab88042be803ab88042be803ab88042be803ab88042b2c017a", "expect": {"ver": 2, "op": 1, "seq": 19, "n": 16, "steps": [[0, 122, 1], [250, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [1000, 43, 1], [1160, 43, 0], [300, 122, 0]], "reports": ["0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "04002b0000000000", "0400000000000000", "0000000000000000"]}},
  {"name": "play_six_keys_and_two_modifiers", "hex": "02011400100a00f80a00fa0a00840a00850a00860a00870a00880a00890a00050a00040a00060a00070a00080a00090a007a0a0078", "expect": {"ver": 2, "op": 1, "seq": 20, "n": 16, "steps": [[10, 120, 1], [10, 122, 1], [10, 4, 1], [10, 5, 1], [10, 6, 1], [10, 7, 1], [10, 8, 1], [10, 9, 1], [10, 5, 0], [10, 4, 0], [10, 6, 0], [10, 7, 0], [10, 8, 0], [10, 9, 0], [10, 122, 0], [10, 120, 0]], "reports": ["0100000000000000", "0500000000000000", "0500040000000000", "0500040500000000", "0500040506000000", "0500040506070000", "0500040506070800", "0500040506070809", "0500040607080900", "0500060708090000", "0500070809000000", "0500080900000000", "0500090000000000", "0500000000000000", "0100000000000000", "0000000000000000"]}},
  {"name": "play_code_limits", "hex": "02011500080a00840a00040a00e50a00650a00f80a00780a00ff0a007f", "board_only": true, "expect": {"ver": 2, "op": 1, "seq": 21, "n": 8, "steps": [[10, 4, 1], [10, 4, 0], [10, 101, 1], [10, 101, 0], [10, 120, 1], [10, 120, 0], [10, 127, 1], [10, 127, 0]], "reports": ["0000040000000000", "0000000000000000", "0000650000000000", "0000000000000000", "0100000000000000", "0000000000000000", "8000000000000000", "0000000000000000"]}},
  {"name": "release_all", "hex": "02020500", "expect": {"ver": 2, "op": 2, "seq": 5}},
  {"name": "ping", "hex": "0203cdab", "expect": {"ver": 2, "op": 3, "seq": 43981}},
  {"name": "reject_bad_version_1_play", "hex": "0101090002000010200300", "expect": {"reject": 1}},
  {"name": "reject_bad_version_1_ping", "hex": "01030900", "expect": {"reject": 1}},
  {"name": "reject_bad_version_1_release_all", "hex": "01020900", "expect": {"reject": 1}},
  {"name": "reject_bad_version_3", "hex": "0301090002000088200308", "expect": {"reject": 1}},
  {"name": "reject_len_empty", "hex": "", "expect": {"reject": 2}},
  {"name": "reject_len_header_short", "hex": "020109", "expect": {"reject": 2}},
  {"name": "reject_len_play_no_n", "hex": "02010900", "expect": {"reject": 2}},
  {"name": "reject_len_play_missing_step", "hex": "0201090002000088", "expect": {"reject": 2}},
  {"name": "reject_len_play_trailing_byte", "hex": "020109000200008820030800", "expect": {"reject": 2}},
  {"name": "reject_len_release_all_extra_byte", "hex": "0202090000", "expect": {"reject": 2}},
  {"name": "reject_len_ping_extra_byte", "hex": "0203090000", "expect": {"reject": 2}},
  {"name": "reject_n_0", "hex": "02010a0000", "expect": {"reject": 3}, "steps": []},
  {"name": "reject_n_17", "hex": "02010b0011640088640008640088640008640088640008640088640008640088640008640088640008640088640008640088640008640088", "expect": {"reject": 3}, "steps": [[100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1], [100, 8, 0], [100, 8, 1]]},
  {"name": "reject_code_00", "hex": "02010c0002000080640000", "board_only": true, "expect": {"reject": 3}, "steps": [[0, 0, 1], [100, 0, 0]]},
  {"name": "reject_code_03", "hex": "02010c0002000083640003", "board_only": true, "expect": {"reject": 3}, "steps": [[0, 3, 1], [100, 3, 0]]},
  {"name": "reject_code_66", "hex": "02010c00020000e6640066", "board_only": true, "expect": {"reject": 3}, "steps": [[0, 102, 1], [100, 102, 0]]},
  {"name": "reject_code_77", "hex": "02010c00020000f7640077", "board_only": true, "expect": {"reject": 3}, "steps": [[0, 119, 1], [100, 119, 0]]},
  {"name": "reject_down_for_a_key_that_is_down", "hex": "02010d0003000088640088640008", "expect": {"reject": 3}, "steps": [[0, 8, 1], [100, 8, 1], [100, 8, 0]]},
  {"name": "reject_up_for_a_key_that_is_up", "hex": "02010e0003000088640008640008", "expect": {"reject": 3}, "steps": [[0, 8, 1], [100, 8, 0], [100, 8, 0]]},
  {"name": "reject_modifier_down_twice", "hex": "02011600030000fa6400fa64007a", "expect": {"reject": 3}, "steps": [[0, 122, 1], [100, 122, 1], [100, 122, 0]]},
  {"name": "reject_modifier_up_while_up", "hex": "020117000300007a6400fa64007a", "expect": {"reject": 3}, "steps": [[0, 122, 0], [100, 122, 1], [100, 122, 0]]},
  {"name": "reject_seven_keys_down", "hex": "020118000e0a00840a00850a00860a00870a00880a00890a008a0a00040a00050a00060a00070a00080a00090a000a", "expect": {"reject": 3}, "steps": [[10, 4, 1], [10, 5, 1], [10, 6, 1], [10, 7, 1], [10, 8, 1], [10, 9, 1], [10, 10, 1], [10, 4, 0], [10, 5, 0], [10, 6, 0], [10, 7, 0], [10, 8, 0], [10, 9, 0], [10, 10, 0]]},
  {"name": "reject_key_left_down", "hex": "02010f0001000088", "expect": {"reject": 3}, "steps": [[0, 8, 1]]},
  {"name": "reject_modifier_left_down", "hex": "02011900030000fa0a00ab64002b", "expect": {"reject": 3}, "steps": [[0, 122, 1], [10, 43, 1], [100, 43, 0]]},
  {"name": "reject_sum_delta_over_100000", "hex": "0201100002a286d0ffff50", "expect": {"reject": 3}, "steps": [[34466, 80, 1], [65535, 80, 0]]},
  {"name": "reject_unknown_op", "hex": "02041100", "expect": {"reject": 5}},
  {"name": "reject_unknown_op_0", "hex": "02001200", "expect": {"reject": 5}},
  {"name": "pc_only_walk_step_delta_65536", "pc_only": true, "steps": [[0, 79, 1], [65536, 79, 0]], "expect": {"error": "per-step delta"}},
  {"name": "accepted", "hex": "0281010078563412", "expect": {"ver": 2, "kind": 129, "seq": 1, "t0_us": 305419896}},
  {"name": "done_play_ok_n2", "hex": "0282010000ff000078563412020c005901", "expect": {"ver": 2, "kind": 130, "seq": 1, "status": 0, "fail_step": 255, "rc": 0, "t0_us": 305419896, "n": 2, "late_us": [12, 345]}},
  {"name": "done_play_ok_n16_longest", "hex": "0282ffff00ff0000ffffffff100000e803d007b80ba00f88137017581b401f28231027f82ae02ec832b036ffff", "expect": {"ver": 2, "kind": 130, "seq": 65535, "status": 0, "fail_step": 255, "rc": 0, "t0_us": 4294967295, "n": 16, "late_us": [0, 1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000, 9000, 10000, 11000, 12000, 13000, 14000, 65535]}},
  {"name": "done_notify_failed_step1", "hex": "0282020001010600efcdab00020500ffff", "expect": {"ver": 2, "kind": 130, "seq": 2, "status": 1, "fail_step": 1, "rc": 6, "t0_us": 11259375, "n": 2, "late_us": [5, 65535]}},
  {"name": "done_aborted_mid_schedule_n1", "hex": "0282030003ff0000efbeadde016400", "expect": {"ver": 2, "kind": 130, "seq": 3, "status": 3, "fail_step": 255, "rc": 0, "t0_us": 3735928559, "n": 1, "late_us": [100]}},
  {"name": "done_aborted_from_queue_n0", "hex": "0282040003ff00000000000000", "expect": {"ver": 2, "kind": 130, "seq": 4, "status": 3, "fail_step": 255, "rc": 0, "t0_us": 0, "n": 0, "late_us": []}},
  {"name": "done_release_all_ok", "hex": "0282050000ff000000000100010000", "expect": {"ver": 2, "kind": 130, "seq": 5, "status": 0, "fail_step": 255, "rc": 0, "t0_us": 65536, "n": 1, "late_us": [0]}},
  {"name": "done_release_all_notify_failed", "hex": "028206000100ffff00000200010000", "expect": {"ver": 2, "kind": 130, "seq": 6, "status": 1, "fail_step": 0, "rc": -1, "t0_us": 131072, "n": 1, "late_us": [0]}},
  {"name": "rejected_bad_schedule", "hex": "02830a0003", "expect": {"ver": 2, "kind": 131, "seq": 10, "reason": 3}},
  {"name": "rejected_queue_full", "hex": "02830b0004", "expect": {"ver": 2, "kind": 131, "seq": 11, "reason": 4}},
  {"name": "rejected_hid_not_subscribed", "hex": "02830d0006", "expect": {"ver": 2, "kind": 131, "seq": 13, "reason": 6}},
  {"name": "pong_flags_0f_subscribed", "hex": "02841400060000002c01f7000fefcdab89", "expect": {"ver": 2, "kind": 132, "seq": 20, "itvl": 6, "latency": 0, "timeout": 300, "mtu": 247, "flags": 15, "board_us": 2309737967}},
  {"name": "pong_flags_07_not_subscribed", "hex": "028415000c000400900105020701000000", "expect": {"ver": 2, "kind": 132, "seq": 21, "itvl": 12, "latency": 4, "timeout": 400, "mtu": 517, "flags": 7, "board_us": 1}},
  {"name": "rejected_by_a_version_1_board", "hex": "0183090001", "pc_only": true, "expect": {"ver": 1, "kind": 131, "seq": 9, "reason": 1}},
  {"name": "rejected_by_a_version_3_board", "hex": "0383090001", "pc_only": true, "expect": {"ver": 3, "kind": 131, "seq": 9, "reason": 1}}
]
```
