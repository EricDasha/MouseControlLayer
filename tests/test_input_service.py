"""InputService hot-path tests (no device or input injection required)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import services.input_service as input_service


class _ReadyStatus:
    available = True
    reason = None
    state = "ready"


class UsesHardwareMouseTests(unittest.TestCase):
    def test_result_is_cached_between_clicks(self):
        service = input_service.InputService(get_backend=lambda: "serial-hid")
        calls = []
        with mock.patch.object(
            input_service,
            "get_backend_status",
            side_effect=lambda name: calls.append(name) or _ReadyStatus(),
        ):
            self.assertTrue(service.uses_hardware_mouse())
            self.assertTrue(service.uses_hardware_mouse())
        # Enumerating COM ports on every click froze the UI thread; one lookup
        # per cache window is the whole point of the fix.
        self.assertEqual(calls, ["serial-hid"])

    def test_native_backend_is_not_hardware(self):
        service = input_service.InputService(get_backend=lambda: "native-sendinput")
        with mock.patch.object(
            input_service, "get_backend_status", return_value=_ReadyStatus()
        ):
            self.assertFalse(service.uses_hardware_mouse())


if __name__ == "__main__":
    unittest.main()
