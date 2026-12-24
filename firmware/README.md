# Helix_BLE firmware

`Helix_BLE/Helix_BLE.ino` is the ESP32-S3 BLE keyboard sketch (NimBLE), advertised as "Guiness". It began as a copy of
`~/Documents/Arduino/Helix_BLE/Helix_BLE.ino` (Plan A Task F1) and has since diverged (Tasks F3 to F5, the A-M6fix
reply-notify retry and the A-FC all-up report retry: bonding, connection logging, the command queue and executor; then
wire protocol v2 and the board's own identity). That sketchbook copy is read-only; edit and flash only this one.

| Path | What |
|---|---|
| `Helix_BLE/Helix_BLE.ino` | the sketch |
| `Helix_BLE/protocol.h` | wire protocol v2: command parser and notification encoders, and the PnP ID (header-only, no Arduino includes) |
| `Helix_BLE/notify_retry.h` | the bounded retry of a refused reply notify (A-M6fix) and of the loop task's all-up HID report after a refused key report or a RELEASE_ALL (A-FC) |
| `test/` | host-compiled tests: of the two headers with `vectors.json`, and of the whole sketch over `stubs/` (below) |
| `pair_board.py` | pairs the board with Windows again ("Pairing") |
| `build/` | compile output (gitignored) |

## Board identity (checked 2026-12-23, after the flash of wire version 2)

| What | Value |
|---|---|
| Chip | ESP32-S3 (QFN56) rev v0.2, BT 5 (LE), dual core 240 MHz, 8 MB embedded PSRAM (esptool `read-mac`) |
| USB interface | Built-in USB-Serial/JTAG (esptool `USB mode: USB-Serial/JTAG`). No CP210x/CH34x bridge. |
| USB VID:PID | `0x303A:0x1001` |
| USB serial / MAC | `10:20:BA:4E:27:70` (the BLE address is `...:71`) |
| Port | `COM4` on 2026-10-22 and 2026-12-23. **Never hard-code it.** Look it up by VID:PID each time (below), because Windows can assign a new number if the cable moves. |
| FQBN | `esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc` |
| Bluetooth device | "Guiness", PnP instance `BTHLE\DEV_1020BA4E2771\8&E129C23&0&1020BA4E2771` |

Always pass the FQBN explicitly. `arduino-cli board list` matches this VID:PID to `esp32:esp32:esp32_family` and to an
unrelated `esp32:esp32:ozobot_drvkit`. `CDCOnBoot=cdc` is required for `Serial` to reach the USB port.

### What the board says it is

The sketch sets the PnP ID (Device Information 0x180A, characteristic 0x2A50): `setup()` gives the library our numbers in
place of its own, which are Apple's, and `onStarted` then writes all seven bytes, because the library always writes source
2. The constants are `identity::` in `protocol.h`; `BOARD_PNP` in `src/input/protocol.py` is the same on the PC.

| Text | Value | Why |
|---|---|---|
| PnP ID, 0x2A50 | bytes `01e50200000002`: source 1 (Bluetooth company id), vendor 0x02E5 (Espressif), product 0x0000, version 0x0200 | the maker of the chip and of the radio software; the version is the wire version, 2.0.0, and changes only with it |
| Device name | "Guiness" | our own; `src/input/link.py` finds the board by it |
| Manufacturer name, 0x2A29 | "Espressif" | the same company as the vendor number |
| Appearance | 0x03C1, keyboard | true |
| HID information | HID 1.11, country 0 | true |
| Battery level | 100 | there is no battery, but the HID profile demands the service and has no "none" |

Windows reads the PnP ID when it pairs and builds its ids from it:

| Pairing | Ids in Windows | State |
|---|---|---|
| of 2026-10-22, old firmware | `VID&0205AC_PID&820A_REV&0210` | replaced on 2026-12-23 |
| of 2026-12-23, wire version 2 | `VID&0102E5_PID&0000_REV&0200` | in use; PnP bytes `01e50200000002`, the keyboard entry is there |

Results of that flash session (2026-12-23 and 24, sketch of aec34d7):

| Step | Result |
|---|---|
| 2, 3 flash, boot | digest matched; `wire=2`, `HID input report found`, `BONDS=1`, no `ERROR` |
| 5 keys | `keys` 150 of 150, `delivery` 0 dropped, extra or out of order of 280, both release probes left nothing down |
| 6 pairing | ids and bytes as above; PONG bonded, encrypted, subscribed |
| 7 link loss | `delivery` PASS; `link_loss_hold` **FAIL**: left Alt and the right arrow stayed down for Windows in 5 of 5 trials, one tap of each lifted them. The run's own repair (`src/input/link_repair.py`) was built after it and has not passed the probe yet |
| 7a to 7d | not done: no proof is written, so no unattended in-game run |
| 8 soak | 3,200 of 3,200 delivered, no link drop in 0.72 h; `realism` passed; `analyze` ended with 1 by "Connection drops" alone, which wants 2 h without a drop |

No model number is added: it would change the attribute table, which Windows keeps from the pairing.

## Shell variables (Git Bash)

Run these in the checkout whose branch will drive the board: a sketch and a PC program of different wire versions don't
work together. The Python environment and the proofs in `data/farm` are always the main checkout's.

```bash
MAIN=/c/Users/Qing_programming/Desktop/helix-claude-clone
REPO=$(git rev-parse --show-toplevel)
PY=$MAIN/.venv/Scripts/python.exe
CLI="/c/Users/Qing_programming/AppData/Local/Programs/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe"
ESPTOOL=$(ls -d ~/AppData/Local/Arduino15/packages/esp32/tools/esptool_py/*/ | tail -1)esptool.exe   # v5.3.0
FQBN=esp32:esp32:esp32s3:USBMode=hwcdc,CDCOnBoot=cdc
echo "$REPO: $(grep -o 'VER = [0-9]*' "$REPO/firmware/Helix_BLE/protocol.h")"   # the checkout and the version of its sketch
```

A new shell has neither the variables nor the folder: `cd` into the checkout and set them again in every call, and read the
last line's output. If it names the main folder while you work in a worktree, everything below would use the wrong sketch.

Before anything that flashes, resets, monitors or connects, Hong says in this session that MapleStory is closed
(H66). If he has not said so, ask him. Never list running programs (H56).

## Port lookup (re-run before each flash, monitor or reset)

```bash
PORT=$("$CLI" board list --format json | "$PY" -c "import json,sys; print(' '.join(p['port']['address'] for p in json.load(sys.stdin)['detected_ports'] if (p['port'].get('properties') or {}).get('vid','').lower()=='0x303a' and p['port']['properties'].get('pid','').lower()=='0x1001'))")
echo "PORT=[$PORT]"   # expect exactly one port
```

## Compile, flash, monitor, reset

| Action | Command | Expected |
|---|---|---|
| Compile | `"$CLI" compile -b "$FQBN" --output-dir $REPO/firmware/build $REPO/firmware/Helix_BLE` | `Sketch uses ... bytes`, exit 0 |
| Compile + flash (first "Before every flash", below) | `"$CLI" compile -b "$FQBN" -u -p $PORT --output-dir $REPO/firmware/build $REPO/firmware/Helix_BLE` | esptool output ending `Hard resetting via RTS pin...`, exit 0 |
| Verify flash | `"$ESPTOOL" --port "$PORT" verify-flash 0x10000 $REPO/firmware/build/Helix_BLE.ino.bin` | `Verification successful (digest matched).`, exit 0 (the board runs the image just built) |
| Monitor | `"$CLI" monitor -p $PORT -c baudrate=115200,dtr=off,rts=off --timestamp` | see "Observed behaviour" |
| Reset | `"$ESPTOOL" --port "$PORT" --no-stub read-mac` | last line `Hard resetting via RTS pin...`, exit 0 |

The reset command uses esptool's default `--after hard-reset`. It connects (default `--before default-reset`, which
enters the ROM bootloader), reads the MAC, then resets into the normal boot. Per the esptool docs
(https://docs.espressif.com/projects/esptool/en/latest/esp32s3/esptool/advanced-options.html): "With
USB-Serial/JTAG, the peripheral interprets the RTS serial control signal as a core reset", and that reset "does not
re-sample the boot strapping pins". The reset does not re-enumerate USB, so COM4 stays.

**Before every flash**, of any version, delete the three proofs that allow unattended runs, because they were made with
the firmware that is on the board now:

```bash
rm -f $MAIN/data/farm/m1.json $MAIN/data/farm/m2.json $MAIN/data/farm/link_loss.json
```

Only `python -m src.farm.measure.focus_check` writes them again (steps 7a to 7d of "Flash session").

Flash an image that is already compiled, here `v2` (`v1` in the same way), and verify it:

```bash
"$CLI" upload -b "$FQBN" -p "$PORT" --input-dir "$REPO/firmware/build/v2"
"$ESPTOOL" --port "$PORT" verify-flash 0x10000 "$REPO/firmware/build/v2/Helix_BLE.ino.bin"
```

`--input-dir` is in `arduino-cli upload --help`; the upload itself has not been run in this form yet.

Serial lines the sketch prints (the order inside one boot is the code order, not a capture):

| Line | Printed by |
|---|---|
| `Starting NimBLE work! wire=2` (version 1 printed no `wire=`) | `setup()`, right after the 3 s host wait |
| `HID input report found` or `ERROR HID input report not found` | `onStarted`, during `begin()` |
| `ERROR PnP ID not found`, only if the library moved the characteristic | `onStarted` |
| `BONDS=<n>` | `setup()`, after `begin()` |
| `OnConnect method executed, advertising again.`, `CONN ev=connect ...`, `PEERS count=<n>` (`WARN PEERS` when more than one) | `onConnect` |
| `CONN ev=auth ...`, `CONN ev=params ...`, `MTU handle=<h> mtu=<n>`, `SUB handle=<h> notify=<0\|1>`, `CIREQ handle=<h>`, `DISC handle=<h> reason=<r>` | the matching callbacks (`CIREQ`: the connection-interval request, sent from `loop()` 1.5 s after connect) |
| `ACCEPTED`, `DONE`, `DROP`, `REJECTED` | per command, from the executor and `onWrite` |
| `NOTIFY ...` | only in a `-DNOTIFY_DIAG=1` build (see "Compile-time flags") |

## Capture procedure (F3 and F5 reuse it)

The monitor opens the COM port for exclusive access, so esptool cannot reset the board while the monitor runs. Every
capture monitor keeps DTR and RTS off (the Monitor command above, A-F2-D1). With the defaults (`dtr=on`, `rts=on`),
closing the monitor reboots the board (see "Observed behaviour").

1. Stop the monitor, then read the "Guiness" last-connected time (command below). This is reading (1).
2. Run the reset command. Expected: `Hard resetting via RTS pin...` and exit 0.
3. Reopen the monitor at once with the Monitor command, with nothing in between. From a script, hold its stdin
   open for the whole capture, for example
   `mkdir -p "$REPO/data"; timeout 60 "$CLI" monitor -p "$PORT" -c baudrate=115200,dtr=off,rts=off --timestamp < <(sleep 65) > "$REPO/data/<name>.log"`.
   arduino-cli ends the monitor when stdin reaches EOF (arduino-cli 1.5.1 `internal/cli/monitor/monitor.go:292-303`),
   so with stdin at EOF it exits at once, exit 0, with an empty log.
4. After the capture, stop the monitor and read the last-connected time again. This is reading (4).

Evidence of the reboot (record which one showed it):
- the `Starting NimBLE work! wire=2` boot line in the reopened capture. Output printed before the monitor opens is queued in
  HWCDC's 256-byte TX ring (esp32 core 3.3.10 `HWCDC.cpp:422`). Once the ring is full, each later line is dropped
  whole (connected path, `:586-604`; at once with `Serial.setTxTimeoutMs(0)`), so a capture keeps the earliest
  ≈ 256 bytes (with the F5 firmware, through the `SUB` line) and loses later lines until the monitor drains the
  ring. The drop-oldest
  policy (`:293-341`) applies only while `isCDC_Connected()` is false. The boot line is the earliest output, so it
  is in the capture. Boot and connect lines past ≈ 256 bytes (`CONN ev=auth`, `MTU`, `CIREQ`, `CONN ev=params`)
  are lost; read link state from a PING's PONG instead. The monitor's timestamps are arrival times, not boot times.
- reading (4) later than reading (1) of the "Guiness" device's `DEVPKEY_Bluetooth_LastConnectedTime`. Compare the two
  readings with each other, not with the reset time: the value can be earlier than esptool's exit (03:54:36.35 for a
  run that exited at 03:54:36.46, see "Observed behaviour"). A second `OnConnect` line in the capture means a later
  reconnect also moved the value.
  ```powershell
  (Get-PnpDeviceProperty -InstanceId 'BTHLE\DEV_1020BA4E2771\8&E129C23&0&1020BA4E2771' -KeyName DEVPKEY_Bluetooth_LastConnectedTime).Data.ToString('o')
  ```
  The value displays ahead of true local time. On 2026-10-21/22 it was 1 h ahead (for example `04:54:36` for a
  03:54:36 reset), which equals the UK BST offset from UTC. That is the offset as observed, not a fixed value:
  *inferred*, it is a local-vs-UTC display offset and becomes 0 h when BST ends (2026-10-25). Compare two readings
  rather than correcting the value; both carry the same offset.

## Host tests

`protocol.h` and `notify_retry.h` have no Arduino dependency, so g++ builds and runs their tests on the PC (no board,
no Arduino core). `firmware/build/` is gitignored; create it first.

```bash
mkdir -p $REPO/firmware/build
g++ -std=c++17 -Wall -Werror -I$REPO/firmware/Helix_BLE $REPO/firmware/test/test_protocol.cpp -o $REPO/firmware/build/test_protocol.exe && $REPO/firmware/build/test_protocol.exe
g++ -std=c++17 -Wall -Werror -I$REPO/firmware/Helix_BLE $REPO/firmware/test/test_notify_retry.cpp -o $REPO/firmware/build/test_notify_retry.exe && $REPO/firmware/build/test_notify_retry.exe
```

Each prints `ALL PASS` and exits 0 (at 7804152: `test_protocol` 41 command vectors, 13 notification vectors, 376 checks;
`test_notify_retry` 92 checks). `test_protocol.cpp` is driven by `firmware/test/vectors.json`, the golden
vectors the Python protocol tests share.

`test/executor_sim.cpp` runs the sketch itself on the PC: it includes `Helix_BLE.ino` whole, over stand-ins for the
Arduino, FreeRTOS, NimBLE and keyboard libraries in `test/stubs/`. It checks the start-up (boot lines, PnP ID) and then
plays 200,000 random scenarios of the command queue and the executor (about 4 s) against the rules that no key stays
down, every report is right and on time, and every command gets one answer. Build it after every change of the sketch:

```bash
g++ -std=c++17 -O2 -Wall -Werror -I$REPO/firmware/test/stubs -I$REPO/firmware/Helix_BLE $REPO/firmware/test/executor_sim.cpp -o $REPO/firmware/build/executor_sim.exe && $REPO/firmware/build/executor_sim.exe
```

It has one thread and a made-up clock, so it shows neither the real Bluetooth stack nor two tasks at the same time, and
the stand-ins hold only what the sketch uses today: a new library call needs a line there. That the sketch builds for the
board is shown only by the Compile row above. pytest runs all three (`tests/input/test_firmware_host.py`,
`tests/input/test_firmware_executor.py`; slow tests).

## Compile-time flags

Both are `#ifndef` guards near the top of `Helix_BLE.ino`; the plain compile and flash commands above build
the defaults.

| Flag | Default | Meaning |
|---|---|---|
| `START_JITTER` | `1` | a command's schedule starts at `t0 = now + U(0, CI)`, CI being the connection interval (PA-D1, PA-rev I8). A probe build may pass `-DSTART_JITTER=0`. |
| `NOTIFY_DIAG` | `0` | `1` makes `notifyPeer` keep each reply's NimBLE return code and print serial `NOTIFY ...` lines (A-M6diag). The default compiles none of that code. |

Pass a flag through `compiler.cpp.extra_flags`, the property `arduino-cli compile --help` shows for extra defines. A
build with the diagnostic on, compiled to its own output directory (add `-u -p "$PORT"` to flash it, as in the
compile and flash row above):

```bash
"$CLI" compile -b "$FQBN" --output-dir $REPO/firmware/build/m6diag --build-property "compiler.cpp.extra_flags=-DNOTIFY_DIAG=1" $REPO/firmware/Helix_BLE
```

Do not override `build.extra_flags`: the esp32 core builds its board defines into it (core 3.3.10 `platform.txt:105`
includes `{build.extra_flags.{build.mcu}}`, the esp32s3 USB defines at `:79`). A flashed diagnostic image stays on the
board until the default build is flashed over it. This `--build-property` form is the one A-M6diag compiled and flashed
(exit 0); it was not re-run for this README.

## Pairing

Run with MapleStory closed (see the rule above) and the board on USB. The board's BLE address is
`10:20:BA:4E:27:71` (`0x1020BA4E2771`). Python reaches the custom characteristics only after pair, reset, reconnect,
not straight after a fresh pair (the spec's "Constraints and facts", Helix `ISSUES.md` #4; root cause not investigated).

1. Unpair and pair again: `"$PY" $REPO/firmware/pair_board.py`. Expected: `connected True PnP 01e50200000002`. It makes
   Windows forget the board, scans for it, connects with `pair=True` and reads the PnP ID. Unpairing and pairing with
   these bleak calls worked on 2026-10-22; the scan in between, the case "Windows does not know the board" and the PnP
   read are new and have not run yet. If Windows refuses the PnP read, the ids of step 3 are the proof.
2. Reset the board with the Capture procedure above (pair, reset, reconnect).
3. Check that Windows installed the keyboard:
   ```powershell
   Get-PnpDevice -PresentOnly -Class Keyboard | Where-Object InstanceId -match '1020BA4E2771' | Select-Object Status, Class, FriendlyName, InstanceId
   ```
   Expected (printed 2026-10-22 after F3's re-pair): one row `OK Keyboard HID Keyboard Device`. The HID entries are not
   named "Guiness" (`Bluetooth Low Energy GATT compliant HID device`, `HID Keyboard Device`), so a `FriendlyName -match
   'Guiness'` filter finds only the Bluetooth entry. They carry the board's address in their instance id, and after a
   pairing with the version 2 firmware also `VID&0102E5_PID&0000_REV&0200`.

**Pairing fails** (the script errors, or there is no keyboard entry after the reset):
1. Reset the board and run the script again; it goes on when Windows no longer knows the board.
2. Switch Bluetooth off and on (`faults.bluetooth_off_on`, `src/input/harness/faults.py`) and run it again.
3. Stop, with the status "the board needs a person": pairing in the Windows Settings is the only way left, and a person
   must do it. Flashing `v1` does not repair a lost pairing.

A new pairing makes the three proofs void, as a flash does: afterwards do steps 1b and 7 to 7d of "Flash session", and
`focus_check title` again.

### Bond evidence

- `BONDS=1` in the boot capture. It is printed by `setup()` inside the first ≈ 256 bytes of boot output, so a capture
  reopened right after a reset keeps it (Capture procedure above).
- A PING's PONG `flags`: bit0 = bonded, bit1 = encrypted (bit2 authenticated, bit3 subscribed; `proto::PongFlag` in
  `protocol.h`). Bonded and encrypted both 1 is the evidence. In Python, `BleLink.ping()` (`src/input/link.py`)
  returns a `Pong` with `.bonded` and `.encrypted` (`src/input/protocol.py`); a soak writes the bits as the `flags`
  field of `pongs.jsonl`.
- Not `onConnect`'s `CONN ev=connect` line: it is printed before encryption and always shows `bonded=0 encrypted=0`
  (A-F5-R I-1). The later `CONN ev=auth` line does show the state, but it falls past the first ≈ 256 bytes and is
  usually dropped (Capture procedure above).
- Link up, for the 60 s hold check: this prints `1` when Windows is connected to the board (WinRT
  `BluetoothLEDevice.ConnectionStatus`, `Connected = 1`). It opens no COM port.
  ```bash
  "$PY" -c "import asyncio; from winrt.windows.devices.bluetooth import BluetoothLEDevice as D; print(int(asyncio.run(asyncio.wait_for(D.from_bluetooth_address_async(0x1020BA4E2771), 10)).connection_status))"
  ```

## Flash session

For the change of the board from wire version 1 to version 2, in one sitting. The reasons are in the spec
(`docs/superpowers/specs/2026-12-22-full-bot-b4-board.md`, 2.8). "This Helix needs version 2" or "newer firmware" at
connect means that the board and this checkout are of different versions; the way out is steps 0 to 3 below, or the
checkout that fits the board.

Until step 2 only programs with version 1 reach the board (the main folder's), after it only programs with version 2.

**Before the sitting:**
- The branch that will drive the board has B4's units U1 to U6 and `python -m src.farm.measure.focus_check` (B6b, unit
  4a), merged and green. `src/farm/human_input.py` is finished: a later change of it makes step 7c void.
- Hong has answered the request below *in this session* and said that MapleStory is closed (H66). Nobody uses the PC, and
  it has had no input for 10 minutes (H15). It is unlocked and will not sleep or lock.
- The terminal is elevated (H174); `focus_check windows` and `focus_check pass` stop with exit 11 without it.
- Both images are compiled (step 0).

**The request to Hong, before the flash:**
> Please close MapleStory and tell me here when it is closed. Leave the PC on and unlocked, and do not use it until I
> write that I am finished. I will put new firmware on the board and test it. This takes about two hours; the longest
> part is a key test of 45 minutes at the end. Once, about 50 minutes after the start, I will ask you to come to the PC
> for half a minute: you move the mouse, press one letter, one volume key and F12, each when the window on the screen
> says so, and then leave the PC alone again. This shows that the bot stops when somebody touches the PC. From then on
> the board works only with the new version of Helix. If you start Helix from the main folder, it will say that it gets
> no answer from the board ("no PONG"), until that folder is updated. You do not need to repair anything when you see
> that.
>
> Yellow test windows will open during the test, each for some seconds to 45 minutes. Please also write whether I may
> bring them to the front myself. If not, please click each one once when it appears.

**In every step:**
- `cd "$REPO"` first. `probe` is `"$PY" -m src.input.harness.probe`, `soak`, `analyze` and `realism` are in the same
  package, `focus_check` is `"$PY" -m src.farm.measure.focus_check`. An agent's next shell call knows none of the
  variables of the one before: write the paths and the `--run` name out in every line.
- A step with a test window runs in the background with the answer to its MapleStory question, only on Hong's word as
  above: `printf 'y\n' | "$PY" -m ...`. Steps 7b, 7d and 8 last longer than an agent's shell allows in the foreground.
- Run the probes of one step in one call, as the table gives them: the question then comes once, and each probe still
  opens its own window. `focus_check` asks it once in each of 7b, 7c and 7d; the same word of Hong answers it.
- The test window must be in front. With Hong's word (the request above asks for it) raise it as soon as it appears, as
  `probe --run-sheet`, step 1, says: by the handle that the tool itself holds, never by a list of the running programs or
  windows (H56); for `focus_check` by the handle it prints ("Its window handle is <n>"), never by the title, because
  the window of `pass` is titled MapleStory. Without his word he clicks each window once. If it is not in front after
  120 s, the tool stops with exit 3 (the soak with 1) and has sent nothing: run that step once more, then stop.
- If a step fails twice, take the way back in its last column and report.

| # | Step | Expected | If not |
|---|---|---|---|
| 0 | Compile both images, no board needed (commands below the table) | two `Helix_BLE.ino.bin`; the check at the end of the commands prints 1 for `v2` and 0 for `v1` | no sitting |
| 1 | `BleLink().connect()` with the new program against the old board | "The board has older firmware (wire version 1); ...", in under 2 s after the connection | stop; `link.py` needs a repair |
| 1b | Delete the three proofs ("Before every flash") | none of the three is there | do not flash |
| 2 | Look the port up; flash the ready image `v2` and verify it ("Compile, flash, monitor, reset") | `digest matched` | flash again once; else flash `v1`, stop |
| 3 | Boot capture ("Capture procedure") | `Starting NimBLE work! wire=2`, `HID input report found`, `BONDS=1`, no `ERROR` | flash `v1`, stop |
| 4 | `connect()`, still with the old pairing | PONG bonded, encrypted, subscribed | go to step 6; the pairing is renewed anyway. Then do step 5 before step 7: no other step tests all keys |
| 5 | `probe --probes keys,delivery,release_mid_hold,release_ordering` | exit 0; `keys` and `delivery` say PASS; no `[review]` line (the two release probes have no PASS line) | a wrong key: the key table in `src/input/protocol.py`; anything else: flash `v1`, stop. The pairing is still the old one, so this is the last point with a cheap way back |
| 6 | Pair again ("Pairing": the script, a reset, the keyboard entry), then `connect()` | ids contain `VID&0102E5_PID&0000_REV&0200`; PnP bytes `01e50200000002`; `connect()` succeeds | "Pairing fails" |
| 7 | Only when 7a listens: `probe --probes delivery,link_loss_hold --run <a name never used>` | both PASS; keep the run folder, step 7a reads its report within the hour | `link_loss_hold` FAIL: the run's own repair did not lift the keys: report it (2.7a in the spec), no unattended in-game run; let 7a end (exit 1), then go on with 7b. If the report or the printed lines say `still down`: let 7a end or end it, stop, and tell Hong "Please press and release the left Alt key and the right arrow key once each, on the PC's own keyboard." `delivery` FAIL: flash `v1`, stop. Exit 3 with `BLOCKED: <file> was not written by probe.py ...` or `BLOCKED: <file> cannot be removed ...`: nothing ran and an older report still lies there: end 7a, move that file away, then 7a and this step again with a new name. |
| 7a | **Started BEFORE step 7**, in the background, from a shell of its own: `focus_check link-loss --report data/probe/<run of step 7>/link_loss_hold/report.txt` (sends nothing; it listens for a person while the probe cuts the link, then reads the report and ends by itself). When it says "Listening", start step 7 with `--run <run of step 7>`, a name never used before, also when step 7 is done again: with an old name it refuses, exit 1. The probe aborted, so no report comes: end it with Ctrl+C. Steps 7 and 7a run from the same checkout: the proof holds the sum of `src/input/link_repair.py` of the checkout in which 7a runs. | exit 0; `link_loss.json` is there. After a FAIL or without a report: exit 1, and `link_loss.json` is gone | read the report's verdict line: FAIL: as in step 7; PASS but refused: its text says whether the watch heard a person (7a and 7 once more, hands off) or nothing at all; else a fault of the command, report it. No unattended in-game run until the file is written |
| 7b | `focus_check windows` (about 15 minutes, 10 of them without a key) | exit 0; the part `windows` in `m1.json` | once more after exit 3 or "close some windows" (only Hong can close his: ask him in step 7c, then run it after that); else keep the output, report it, go on. If Windows does not list the board under its own name, the pairing is not right: step 6 once more, then 1b, 7 and 7a again |
| 7c | Write to Hong that he is needed now for half a minute; when he says that he is at the PC: `focus_check windows --person`. Then ask him to leave mouse and keyboard alone, and go on when he has answered | exit 0; the part `person` in `m1.json` | once more while he is there; else report it, go on. If he does not come within 15 minutes: do 7d and 8 first and 7c after step 8, never during it |
| 7d | `focus_check pass --pictures $MAIN/data/farm/pictures/20261223-134625-patch-check/pictures` (about 12 minutes; any recording of `record_game` that shows the game free will do) | exit 0; the part `pass` in `m2.json` | once more; else keep the output, report it, go on |
| 8 | `soak --commands 3200 --seed 1` (about 45 minutes, nobody touches the PC), then `analyze` and `realism` on its folder. Fewer commands cannot pass: `realism` needs 1,000 samples of each judged type | both exit 0. Known: `analyze` ends with 1 by "Connection drops" alone, because it wants 2 h without a drop and this soak lasts 0.7 h | compare with `$MAIN/data/soak/v3-1`, the last long version 1 soak, before judging |
| 9 | Write date, ids and results into "Board identity" above; tell Hong that the sitting is over and he can use the PC again | | |

No unattended in-game run until 7, 7a, 7b, 7c and 7d have passed and `focus_check title` (from recordings, no board) has
written its part.

Step 0, with the variables from above. `b36a9e7` is the last commit with the version 1 sketch (the main folder's branch
`p1b-route-walking` has the same one at 9aefaaa):

```bash
"$CLI" compile -b "$FQBN" --warnings all --output-dir "$REPO/firmware/build/v2" "$REPO/firmware/Helix_BLE"
git -C "$MAIN" worktree add --detach "$MAIN/.worktrees/fw-v1" b36a9e7
"$CLI" compile -b "$FQBN" --output-dir "$REPO/firmware/build/v1" "$MAIN/.worktrees/fw-v1/firmware/Helix_BLE"
git -C "$MAIN" worktree remove "$MAIN/.worktrees/fw-v1"
for v in v2 v1; do echo "$v $(grep -a -c 'wire=%u' "$REPO/firmware/build/$v/Helix_BLE.ino.bin")"; done   # v2 1, v1 0
```

Both compiled on 2026-12-22 without a warning from our files: `v2` at 6b43991 578,429 bytes of program (44%) and 32,764
bytes of globals (9%), `v1` 578,069 and 32,764. Compile `v2` again from the commit that is flashed.

**The way back** (the undo image): delete the proofs, flash `v1`, verify it. The pairing stays valid, and the old ids
come back only with another new pairing. Then only version 1 programs reach the board: tell Hong that the Helix in the
main folder works as before. Do 7 to 7d again after the next flash of `v2`
(7a starts first and needs a new run of the probe), and `focus_check title`.

## Protocol v2

The PC and the board speak a binary protocol, version byte `2`, little-endian: ops `PLAY` (1, a schedule of up to 16
steps, each one key down or up), `RELEASE_ALL` (2) and `PING` (3); notifications `ACCEPTED`, `DONE`, `REJECTED` and
`PONG`. A step carries the HID usage number of its key, so a new key needs no new firmware. The board refuses every
command of another version with `REJECTED`, reason 1, and presses nothing. The first four bytes of a command and the whole
`REJECTED` answer stay the same in every later version, so a program can always name a board that is too old or too new.
Where it is defined:

- `docs/superpowers/specs/2026-12-22-full-bot-b4-board.md` 2.1 to 2.5: version 2, its checks and what happens to held keys.
- `docs/superpowers/plans/2026-10-21-p1a-input.md`, contract C1, and `docs/decisions.md` PA-D1: version 1 and the start jitter.
- `Helix_BLE/protocol.h`: the board side. `src/input/protocol.py`: the PC side.
- `test/vectors.json`: golden vectors both sides are tested against (`test_protocol.cpp` and the Python tests).
- The three UUIDs (spec `docs/superpowers/specs/2026-10-21-p1a-input-over-bluetooth-design.md`, "Constraints and
  facts"): service `a723b49a-2b53-46a6-a2db-02bb9e9a577c`; command characteristic
  `61adcd67-20e9-4c38-b1d0-879445c5b732` (READ | WRITE); notify characteristic
  `89f7c2ca-89b5-4234-905c-d4a931feaa3b` (NOTIFY).

## Observed behaviour (2026-10-22, Task F2, on the unmodified sketch)

Recorded before F3 to F5 changed the sketch, so the boot lines named here are that sketch's. The monitor and reset
behaviour is the host's and the board's.

- **Boot output is buffered, not lost.** Output printed before the monitor opens is delivered when it opens (host
  timestamps about 2 s after open). In a run with `dtr=off,rts=off` the boot lines arrived while
  `LastConnectedTime` did not move, so they came from the earlier esptool reset, not a new boot. The boot line is
  therefore usually present after a reset. It does not prove *when* the boot happened, though: the timestamps show
  arrival time, not boot time.
- **Closing the monitor with its defaults (`dtr=on`, `rts=on`) reboots the board.** Three times, `LastConnectedTime`
  moved to 0.2-0.7 s after the monitor closed (03:51:58 → 03:51:59.07, 03:53:25.96 → 03:53:26.63,
  03:53:54.64 → 03:53:54.82). With `-c baudrate=115200,dtr=off,rts=off` it did not move at close. *Inferred:* the
  DTR/RTS drop at close is read as a reset. So a default monitor session ends with an extra reboot, and the next
  capture shows that reboot's buffered boot lines.
- Whether opening the monitor with its defaults also resets the board was not isolated.
- An esptool reset with no monitor open moved `LastConnectedTime` to the reset time (03:54:36.35, esptool exited at
  03:54:36.46).
