**语言 / Language / 日本語 / 언어**: [简体中文](README.zh-Hans.md) | [繁體中文](README.zh-Hant.md) | [English](README.en.md) | [日本語](README.ja.md) | [한국어](README.ko.md)

---

# MouseControlLayer

<div align="center">

[![Windows CI](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml/badge.svg)](https://github.com/EricDasha/MouseControlLayer/actions/workflows/windows-ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/EricDasha/MouseControlLayer?color=2ea44f&label=release)](https://github.com/EricDasha/MouseControlLayer/releases/latest)
[![License](https://img.shields.io/github/license/EricDasha/MouseControlLayer)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%2B-0078d4?logo=windows)]

</div>

A Windows mouse/keyboard control layer for cursor locking, auto clicking, hotkeys, and simple macros. An optional RP2040 hardware HID input backend is included for programs that drop injected `SendInput` events.

- [Latest Release<img src="https://img.shields.io/github/v/release/EricDasha/MouseControlLayer?color=green" />](https://github.com/EricDasha/MouseControlLayer/releases/latest)
- [Macro examples](examples/mouse-macros/en/README.md)
- [Issues](https://github.com/EricDasha/MouseControlLayer/issues)

## Release / Auto-build

Pushing a `v*` SemVer tag triggers a GitHub Actions release build:

```bash
git tag v1.2.1
git push origin v1.2.1
```

Each release contains:

- `MCL-<version>-windows-x64.zip`: PyInstaller-built Windows x64 executable.
- `MCL-<version>-windows-x64.zip.sha256`: SHA-256 checksum.

You can also re-run the `Release` workflow manually with an existing tag.

## 🚀 Features

- **Cursor locking**: virtual screen center, primary display center, current window center, or custom position
- **Auto clicker**: toggle, hold-key, or hold-mouse triggers; optional left/right swap source; per-profile settings
- **Simple macros**: mouse click/down/up, keys, delays, loops, movement, scroll — built in UI or loaded from JSON
- **Window rules**: apply behavior only to selected processes/windows, auto lock/unlock on foreground switch
- **Input backends**: `SendInput` (native/Python), `window-message`, and RP2040 hardware HID (below)
- **Daily use**: system tray, global hotkeys, launch on startup, light/dark theme, multilingual UI

## How to Dev

### env

- Windows 10+
- Python 3.9+

### dev

```bash
python -m pip install -r requirements.txt
python mouse_center_lock_gui.py
```

### test

```bash
python -m unittest discover -s tests -v
```

### build

```bash
python build.py
```

Artifacts:

```text
dist/MouseControlLayer.exe
release/MCL-<version>-windows-x64.zip
```

Options: `--skip-test`, `--dev`, `--clean-only`, `--no-archive`.

## 📚 Implementation notes

### Input backends

All clicks share a down → hold → up route instead of placing down/up in one `SendInput` batch, so frame-polling games don't miss clicks. With `Mouse down hold (ms)` = `0`, the clicker uses an automatic 50% duty cycle clamped to 8–50ms.

| Backend | Notes |
|---|---|
| `native-sendinput` | default; bundled Rust DLL (scan-code / Unicode) |
| `python-sendinput` | Python/ctypes SendInput fallback |
| `window-message` | posts to the foreground window message chain |
| `virtual-hid` / `hardware-hid` | reserved, no driver yet |
| `serial-hid` | RP2040 hardware HID over USB CDC (needs a dev board) |

### Hardware HID (RP2040)

`SendInput` events carry an injected-input marker that Raw Input-only programs drop. `serial-hid` takes another path: an RP2040 board enumerates as a **real HID mouse**, MCL sends commands over serial, and the board emits HID events the target sees as a physical mouse.

Setup:

1. Buy an `RP2040-Zero` bare board (Type-C, ~$1.5–2.5) and a data-capable Type-C→USB-A cable.
2. Hold `BOOTSEL` while plugging in → `RPI-RP2` drive appears → drag in the `.uf2` from `rp2040/firmware/`.
3. When `CIRCUITPY` appears, copy `boot.py`, `code.py`, `lib/` from `rp2040/circuitpython/` to its root, then replug.
4. In the Advanced page, set the clicker profile backend to `Serial HID (RP2040 hardware)`.

The COM port may change across replugs; MCL finds the board by VID/PID, not by port. Full wiring, protocol, and verification checklist: [docs/hardware-hid-setup.md](docs/hardware-hid-setup.md). C firmware (TinyUSB) sources are in `rp2040/src/` and need the Pico SDK.

## Compatibility

MCL is a user-mode input tool (`SendInput`, window messages, global hooks), not a driver. Input may be dropped by:

- windows running at higher integrity (elevated)
- Raw Input / driver-level input readers
- games/anti-cheat that filter injected input
- targets strict about focus, hold duration, or frame sampling

Check order: permission level match → click hold too short → backend selection. If it still fails, open an [issue](https://github.com/EricDasha/MouseControlLayer/issues) with the target program, config, and log.

## Docs

- [Changelog](CHANGELOG.md)
- [Input backend roadmap](docs/backend-roadmap.md)
- [Hardware HID wiring/protocol/verification](docs/hardware-hid-setup.md)
- [Mouse macro examples & reference](examples/mouse-macros/en/README.md)

## 📜 License

[GPL-3.0](LICENSE)