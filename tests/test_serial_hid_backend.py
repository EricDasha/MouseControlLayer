"""Serial HID backend tests (no hardware required; all serial I/O mocked)."""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.input_backends as input_backends
import services.serial_hid_backend as shb


class _FakePort:
    def __init__(self, device, vid, pid):
        self.device = device
        self.vid = vid
        self.pid = pid
        self.description = "MCL HID"


class SerialHidConnectionMockedTest(unittest.TestCase):
    def setUp(self):
        self._serial_patcher = mock.patch.object(shb, "SERIAL_AVAILABLE", True)
        self._serial_patcher.start()
        self.addCleanup(self._serial_patcher.stop)
        fake_serial = mock.MagicMock()
        fake_serial.tools.list_ports.comports.return_value = [
            _FakePort("COM9", shb.RP2040_VID, shb.RP2040_PID)
        ]
        self._fake_serial = mock.patch.object(shb, "serial", fake_serial)
        self._fake_serial.start()
        self.addCleanup(self._fake_serial.stop)
        shb.get_instance().disconnect()
        self.addCleanup(shb.get_instance().disconnect)

    def test_detect_port_without_opening(self):
        conn = shb.SerialHidConnection()
        self.assertEqual(conn.detect_port(), "COM9")
        self.assertFalse(conn.is_connected)

    def test_detect_circuitpython_fallback_vid_pid(self):
        conn = shb.SerialHidConnection()
        conn._list_ports = lambda: [_FakePort("COM7", 0x2E8A, 0x101F)]
        self.assertEqual(conn.detect_port(), "COM7")

    def test_send_fails_silently_when_disconnected(self):
        conn = shb.SerialHidConnection()
        self.assertFalse(conn.send("C"))

    def test_backend_button_mapping(self):
        hid = shb.SerialHidBackend()
        sent = []
        hid.send = lambda cmd: (sent.append(cmd), True)[1]
        self.assertTrue(hid.mouse_down("left"))
        self.assertTrue(hid.mouse_up("left"))
        self.assertTrue(hid.mouse_down("right"))
        self.assertTrue(hid.mouse_up("right"))
        self.assertTrue(hid.mouse_down("middle"))
        self.assertTrue(hid.mouse_up("middle"))
        self.assertEqual(sent, ["C", "R", "U", "V", "M", "N"])

    def test_backend_move_splits_axes(self):
        hid = shb.SerialHidBackend()
        sent = []
        hid.send = lambda cmd: (sent.append(cmd), True)[1]
        with mock.patch.object(shb.time, "sleep"):
            self.assertTrue(hid.mouse_move_relative(10, -5))
        self.assertEqual(sent, ["x10", "y-5"])

    def test_backend_move_chunks_beyond_127(self):
        hid = shb.SerialHidBackend()
        sent = []
        hid.send = lambda cmd: (sent.append(cmd), True)[1]
        with mock.patch.object(shb.time, "sleep"):
            self.assertTrue(hid.mouse_move_relative(300, -200))
        self.assertEqual(sent, ["x127", "x127", "x46", "y-127", "y-73"])

    def test_backend_rejects_unsupported_side_buttons(self):
        hid = shb.SerialHidBackend()
        sent = []
        hid.send = lambda cmd: (sent.append(cmd), True)[1]
        self.assertFalse(hid.mouse_down("x1"))
        self.assertFalse(hid.click_mouse("x2"))
        self.assertEqual(sent, [])

    def test_status_uses_cached_port_lookup(self):
        backend = input_backends.SerialHidBackend()
        with mock.patch.object(
            input_backends, "serial_port_name", return_value="COM9"
        ) as lookup, mock.patch.object(
            shb, "find_device_port", side_effect=AssertionError("must not enumerate")
        ):
            status = backend.status()
        self.assertTrue(status.available)
        lookup.assert_called_once()

    def test_connect_failure_backs_off(self):
        hid = shb.SerialHidBackend()
        calls = []
        hid._conn.connect = lambda: (calls.append(1), False)[1]
        with mock.patch.object(shb.time, "monotonic", return_value=100.0):
            self.assertFalse(hid.ensure_connected())
            self.assertFalse(hid.ensure_connected())
        self.assertEqual(len(calls), 1)
        with mock.patch.object(shb.time, "monotonic", return_value=103.0):
            self.assertFalse(hid.ensure_connected())
        self.assertEqual(len(calls), 2)

    def test_registry_status_when_no_device(self):
        with mock.patch.object(shb, "SERIAL_AVAILABLE", False), mock.patch.object(
            input_backends, "SERIAL_AVAILABLE", False
        ):
            status = input_backends.get_backend_status("serial-hid")
            self.assertFalse(status.available)
            self.assertEqual(status.reason, "pyserial_not_installed")

    def test_registry_status_ready_when_device_present(self):
        with mock.patch.object(
            input_backends, "_SERIAL_PORT_CACHE", (0.0, None)
        ), mock.patch.object(
            shb.SerialHidConnection, "detect_port", return_value="COM9"
        ):
            status = input_backends.get_backend_status("serial-hid")
            self.assertTrue(status.available)
            self.assertIsNone(status.reason)


if __name__ == "__main__":
    unittest.main()
