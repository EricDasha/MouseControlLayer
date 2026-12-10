"""
RP2040 serial HID backend for MCL.

Communicates with RP2040 firmware via USB CDC serial (115200 baud).
The RP2040 enumerates as a real USB HID mouse, bypassing all
LLMHF_INJECTED detection in games like NIKKE.

NOTE: [unverified] on real hardware - protocol agreed against
rp2040/src/main.c, no board available for on-device verification.

Protocol (newline-terminated ASCII):
    C = left button down
    R = left button up
    U = right button down
    V = right button up
    M = middle button down
    N = middle button up
    x<delta> = move X axis (relative, -127..127)
    y<delta> = move Y axis (relative, -127..127)
    s<ms> = sleep delay
"""
from __future__ import annotations

import time
from typing import Optional

from app_logging import log_message

try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    serial = None  # type: ignore
    SERIAL_AVAILABLE = False


# VID/PID pairs the MCL firmware is known to enumerate as.
# 0xC0DE/0x1234 = custom TinyUSB C firmware (rp2040/src).
# 0x2E8A/0x101F = Waveshare RP2040-Zero under CircuitPython before boot.py
# re-identifies it (checked against adafruit/circuitpython mpconfigboard.mk).
KNOWN_DEVICES = (
    (0xC0DE, 0x1234),
    (0x2E8A, 0x101F),
)
RP2040_VID = 0xC0DE
RP2040_PID = 0x1234
BAUD_RATE = 115200
WRITE_TIMEOUT = 0.1

_BUTTON_MAP = {
    "left": ("C", "R"),
    "right": ("U", "V"),
    "middle": ("M", "N"),
}


class SerialHidConnection:
    """Manages serial connection to RP2040 HID device."""

    def __init__(self, port: Optional[str] = None):
        self._port = port
        self._serial = None

    def _list_ports(self):
        if not SERIAL_AVAILABLE:
            return []
        return list(serial.tools.list_ports.comports())

    def detect_port(self) -> Optional[str]:
        """Scan COM ports for RP2040 HID device (no side effects, no opens)."""
        for info in self._list_ports():
            vid = getattr(info, "vid", None)
            pid = getattr(info, "pid", None)
            if (vid, pid) in KNOWN_DEVICES:
                return info.device
        return None

    def connect(self) -> bool:
        """Open serial connection to RP2040."""
        if not SERIAL_AVAILABLE:
            log_message("pyserial not installed, serial-hid backend unavailable")
            return False

        port = self._port or self.detect_port()
        if not port:
            log_message("RP2040 HID device not found on any COM port")
            return False

        try:
            self._serial = serial.Serial(
                port,
                BAUD_RATE,
                timeout=0.1,
                write_timeout=WRITE_TIMEOUT,
            )
            time.sleep(0.1)
            log_message(f"RP2040 HID connected: {port} @ {BAUD_RATE}")
            return True
        except Exception as exc:
            log_message(f"RP2040 HID connect failed: {port} - {exc}")
            self._serial = None
            return False

    def disconnect(self) -> None:
        if self._serial and self._serial.is_open:
            self._serial.close()
            self._serial = None

    @property
    def is_connected(self) -> bool:
        return self._serial is not None and self._serial.is_open

    def send(self, cmd: str) -> bool:
        """Send a single command line to RP2040."""
        if not self.is_connected or self._serial is None:
            return False
        try:
            self._serial.write((cmd.strip() + "\n").encode("ascii"))
            return True
        except Exception as exc:
            log_message(f"RP2040 HID send failed: {exc}")
            self.disconnect()
            return False


class SerialHidBackend:
    """Hardware HID backend that sends commands to RP2040 over serial."""

    CONNECT_RETRY_INTERVAL_S = 2.0

    def __init__(self) -> None:
        self._conn = SerialHidConnection()
        self._next_connect_try = 0.0

    @property
    def available(self) -> bool:
        if not SERIAL_AVAILABLE:
            return False
        return self._conn.is_connected

    def ensure_connected(self) -> bool:
        if self._conn.is_connected:
            return True
        now = time.monotonic()
        if now < self._next_connect_try:
            return False
        if self._conn.connect():
            return True
        # Do not enumerate/open the port on every click while the board is gone.
        self._next_connect_try = now + self.CONNECT_RETRY_INTERVAL_S
        return False

    def disconnect(self) -> None:
        self._conn.disconnect()

    def _button_codes(self, button: str):
        """Return (down, up) command codes, or None for unsupported buttons."""
        codes = _BUTTON_MAP.get(str(button or "").lower())
        if codes is None:
            log_message(f"SerialHidBackend: button '{button}' is not supported by the firmware")
        return codes

    def click_mouse(self, button: str = "left") -> bool:
        codes = self._button_codes(button)
        if codes is None:
            return False
        down, up = codes
        if not self.send(down):
            return False
        time.sleep(0.02)
        return self.send(up)

    def mouse_down(self, button: str = "left") -> bool:
        codes = self._button_codes(button)
        if codes is None:
            return False
        return self.send(codes[0])

    def mouse_up(self, button: str = "left") -> bool:
        codes = self._button_codes(button)
        if codes is None:
            return False
        return self.send(codes[1])

    def mouse_move_relative(self, dx: int, dy: int) -> bool:
        # The firmware accepts a single -127..127 delta per line; split larger moves.
        for command, delta in (("x", int(dx)), ("y", int(dy))):
            remaining = delta
            while remaining != 0:
                step = max(-127, min(127, remaining))
                if not self.send(f"{command}{step}"):
                    return False
                remaining -= step
                if remaining:
                    time.sleep(0.002)
        return True

    def press_key(self, key: str) -> bool:
        """RP2040 HID backend only supports mouse; keys fall through."""
        return False

    def send(self, cmd: str) -> bool:
        if not self.ensure_connected():
            return False
        return self._conn.send(cmd)


_instance: Optional[SerialHidBackend] = None


def get_instance() -> SerialHidBackend:
    global _instance
    if _instance is None:
        _instance = SerialHidBackend()
    return _instance


def find_device_port() -> Optional[str]:
    """Detect RP2040 HID port without opening any connection."""
    return SerialHidConnection().detect_port()


def is_device_connected() -> bool:
    return get_instance().available
