# RP2040 Serial HID Setup (MCL Hardware Input)

> Status: firmware + PC backend implemented, **[unverified] on real board**.
> Board detected on this machine as MicroPython v1.19.1 (COM3,
> `VID 0x2E8A / PID 0x0005`) — see §0. Nothing flashed yet.

## 0. What is actually plugged in right now (verified 2026-09-21)

- PnP scan: `USB\VID_2E8A&PID_0005\4250304638303308` → **USB Composite Device + `COM3`**, Status OK.
- No `RPI-RP2` mass-storage volume present → board is **not** in BOOTSEL mode.
- USB-CDC probe on COM3 (115200, DTR+RTS): after Ctrl-C + CR the board answered
  `MicroPython v1.19.1 on 2022-06-18; Raspberry Pi Pico with RP2040` and
  `sys.implementation.name == micropython`.
- `DEVPKEY_Device_BusReportedDeviceDesc` = `Board in FS mode`.
- Conclusion: **pre-installed MicroPython firmware, running normally.**
  It enumerates CDC serial only — **no HID mouse yet**, so MCL `serial-hid`
  must NOT be used against it before flashing (it would send mouse commands
  into a Python REPL).

## 1. What to buy (already done)

| Item | Spec | Note |
|---|---|---|
| RP2040-Zero dev board | USB Type-C, BOOTSEL button present | Bare board, no soldering |
| Data cable | Type-C to USB-A, **data-capable** (not charge-only) | Phone cable OK if it transfers data |

Avoid: enclosed "HID emulator" products (BOOTSEL locked), Leonardo (old 32U4),
ESP32 (USB HID is software-bridged, unstable).

## 2. Flash path A — CircuitPython + two .py files (recommended, no toolchain)

Why: the board already runs MicroPython, so the BOOTSEL drag-drop flow is known
good on this exact unit. CircuitPython keeps the same flow (one `.uf2` drag-drop)
then everything else is **file copy** — no compiler, no SDK, no driver, no signing.

1. Hold `BOOTSEL`, plug USB → `RPI-RP2` drive appears.
2. Get the board-specific build (stable 10.3.1, verified 2026-09-21):
   - Already vendored in this repo: `rp2040/firmware/adafruit-circuitpython-waveshare_rp2040_zero-en_US-10.3.1.uf2`
     (1,937,408 bytes, UF2 magic verified) — flash offline, no download needed.
   - Upstream fallback: `https://downloads.circuitpython.org/bin/waveshare_rp2040_zero/en_US/adafruit-circuitpython-waveshare_rp2040_zero-en_US-10.3.1.uf2`
     (board page: `https://circuitpython.org/board/waveshare_rp2040_zero/`).
3. Drag the `.uf2` into `RPI-RP2`. Board reboots; a `CIRCUITPY` drive appears.
4. Copy `rp2040/circuitpython/boot.py` then `rp2040/circuitpython/code.py`
   to the `CIRCUITPY` drive root. (`boot.py` forces USB identity to
   HID mouse + CDC serial, VID `0xC0DE` / PID `0x1234`; `code.py` reads the
   command protocol and reports HID mouse events. Needs the `adafruit_hid`
   library bundle on the drive — `adafruit_hid.mouse`.)
5. Eject / replug. Verify: Device Manager shows a HID mouse **and** a COM port
   with VID `0xC0DE` / PID `0x1234`.

Fallback VID/PID note: stock CircuitPython for this board enumerates as
`VID 0x2E8A / PID 0x101F` (per `mpconfigboard.mk` upstream) **until**
`boot.py` re-identifies it. MCL accepts both pairs for detection.

## 3. Flash path B — TinyUSB C firmware (advanced, needs Pico SDK)

Sources live in `rp2040/src/` (`main.c`, `usb_descriptors.c`, `tusb_config.h`,
`CMakeLists.txt`). Same BOOTSEL drag-drop flow, output `mcl_hid.uf2`.

```bash
# once: export PICO_SDK_PATH=/path/to/pico-sdk
cd rp2040
cmake -S . -B build -DPICO_BOARD=waveshare_rp2040_zero
cmake --build build
# output: build/mcl_hid.uf2
```

Toolchain assumption: `arm-none-eabi-gcc` + Pico SDK. Not built or verified here
(no compiler on this machine).

## 4. Serial protocol (PC -> board, `\n`-terminated ASCII)

| Command | Effect |
|---|---|
| `C` / `R` | left button down / up |
| `U` / `V` | right button down / up |
| `M` / `N` | middle button down / up |
| `x<dx>` / `y<dy>` | relative move, -127..127 per report |
| `s<ms>` | on-board sleep (0..9999) |

Example: `C\n` ... `R\n` = one left click.

Board answers with standard HID mouse reports. No keyboard in v1;
`press_key` returns False and MCL callers fall back.

## 5. MCL backend wiring

- Select backend `serial-hid` (per-profile `inputBackend` or global).
- `services/serial_hid_backend.py` scans COM ports for the known VID/PID pairs
  (`KNOWN_DEVICES`), opens 115200 baud, sends the protocol above.
- `services/input_service.py` routes `_mouse_button` and
  `mouse_move_relative` through the serial backend when selected.
- `services/input_backends.py` `SerialHidBackend.status()` reports `ready`
  when a known VID/PID port exists, without opening it.

## 6. First-flash verification checklist (verified 2026-09-21)

- [x] `CIRCUITPY` drive appears after CircuitPython `.uf2` drag-drop
- [x] `boot.py` + `code.py` (+ `adafruit_hid` lib) copied to drive root
- [x] Replug: HID mouse **and** COM port with VID `0xC0DE` / PID `0x1234`
      (verified: `HID\VID_C0DE&PID_1234`, `COM5`)
- [x] HID move path proven end-to-end (COM5 → `x±10`/`x±50` → cursor moves
      symmetrically, round-trip lands exactly on start; small-move scaling is
      Windows pointer ballistics, raw HID deltas are lossless)
- [ ] Click path (`C`/`R`) in a safe target (Notepad) — same channel+library as
      move, deliberately not fired blindly; user to verify intentionally
- [ ] MCL `serial-hid` status shows `ready`, click in NIKKE menu responds
      (blocked on: `pyserial` in requirements, spec hiddenimports, UI option)

## 7. Known limits

- Mouse only in v1 (no keyboard HID, no wheel report — byte reserved 0).
- One HID report per move command; big moves need repeated `x`/`y`.
- Fixed-interval clicking can still be flagged by server-side heuristics;
  add jitter in the MCL profile.
