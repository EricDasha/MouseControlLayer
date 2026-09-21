# code.py - MCL HID mouse bridge (CircuitPython, Waveshare RP2040-Zero)
# Reads newline-terminated ASCII commands from USB CDC console,
# emits them as real USB HID mouse reports.
# Protocol: C R U V M N x<dx> y<dy> s<ms>
# Copy to CIRCUITPY drive root. Needs adafruit_hid in /lib.
import sys
import time

import usb_hid
from adafruit_hid.mouse import Mouse

mouse = Mouse(usb_hid.devices)

CLAMP = 127


def clamp(raw):
    try:
        n = int(raw)
    except (ValueError, TypeError):
        return 0
    return max(-CLAMP, min(CLAMP, n))


def handle(line):
    if not line:
        return
    head = line[0]
    arg = line[1:].strip()
    if head in ("C", "c"):
        mouse.press(Mouse.LEFT_BUTTON)
    elif head in ("R", "r"):
        mouse.release(Mouse.LEFT_BUTTON)
    elif head in ("U", "u"):
        mouse.press(Mouse.RIGHT_BUTTON)
    elif head in ("V", "v"):
        mouse.release(Mouse.RIGHT_BUTTON)
    elif head in ("M", "m"):
        mouse.press(Mouse.MIDDLE_BUTTON)
    elif head in ("N", "n"):
        mouse.release(Mouse.MIDDLE_BUTTON)
    elif head in ("X", "x"):
        mouse.move(clamp(arg) if arg else 0, 0, 0)
    elif head in ("Y", "y"):
        mouse.move(0, clamp(arg) if arg else 0, 0)
    elif head in ("S", "s"):
        try:
            ms = max(0, min(9999, int(arg) if arg else 0))
        except ValueError:
            ms = 0
        if ms:
            time.sleep(ms / 1000.0)


print("MCL-HID ready")
while True:
    try:
        line = sys.stdin.readline()
    except Exception:
        time.sleep(0.05)
        continue
    if line:
        try:
            handle(line.strip())
        except Exception:
            time.sleep(0.05)
