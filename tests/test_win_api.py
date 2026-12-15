import ctypes
import unittest
from unittest import mock

import win_api


class WinApiTests(unittest.TestCase):
    def tearDown(self):
        win_api._ACTIVE_HOTKEY_BINDINGS.clear()
    def test_detect_duplicate_hotkeys_reports_internal_duplicates(self):
        spec = {"modCtrl": True, "modAlt": True, "modShift": False, "modWin": False, "key": "K"}
        errors = win_api._detect_duplicate_hotkeys([
            (1, spec),
            (2, {"modCtrl": True, "modAlt": True, "modShift": False, "modWin": False, "key": "K"}),
        ])
        self.assertEqual(len(errors), 1)
        self.assertIn("Duplicates another app hotkey setting", errors[0])

    def test_register_hotkeys_skips_lock_and_unlock(self):
        settings = {
            "hotkeys": {
                "lock": {"modCtrl": False, "modAlt": False, "modShift": False, "modWin": False, "key": "F9"},
                "unlock": {"modCtrl": False, "modAlt": False, "modShift": False, "modWin": False, "key": "F10"},
                "toggle": {"modCtrl": False, "modAlt": False, "modShift": False, "modWin": False, "key": "F1"},
            },
        }
        registered = []

        def fake_register(hotkey_id, mod_flags, vk):
            registered.append(hotkey_id)
            return True, None

        with mock.patch.object(win_api, "try_register_hotkey", side_effect=fake_register):
            success, errors = win_api.register_hotkeys(settings)

        self.assertTrue(success)
        self.assertEqual(errors, [])
        self.assertEqual(registered, [win_api.HOTKEY_ID_TOGGLE])

    def test_register_hotkeys_records_hook_bindings_and_unregister_clears(self):
        settings = {
            "hotkeys": {
                "toggle": {"modCtrl": False, "modAlt": False, "modShift": False, "modWin": False, "key": "F1"},
            },
        }
        with mock.patch.object(win_api, "try_register_hotkey", return_value=(True, None)):
            win_api.register_hotkeys(settings)
        self.assertEqual(
            win_api._ACTIVE_HOTKEY_BINDINGS,
            {(0, win_api.key_to_vk("F1")): win_api.HOTKEY_ID_TOGGLE},
        )

        with mock.patch.object(win_api.user32, "UnregisterHotKey", return_value=1):
            win_api.unregister_hotkeys()
        self.assertEqual(win_api._ACTIVE_HOTKEY_BINDINGS, {})

    def test_register_hotkeys_does_not_bind_failed_registration(self):
        settings = {
            "hotkeys": {
                "toggle": {"modCtrl": False, "modAlt": False, "modShift": False, "modWin": False, "key": "F1"},
            },
        }
        with mock.patch.object(win_api, "try_register_hotkey", return_value=(False, "taken")):
            success, errors = win_api.register_hotkeys(settings)
        self.assertFalse(success)
        self.assertEqual(len(errors), 1)
        self.assertEqual(win_api._ACTIVE_HOTKEY_BINDINGS, {})

    def test_try_register_hotkey_uses_no_repeat_flag(self):
        with mock.patch.object(win_api.user32, "RegisterHotKey", return_value=1) as register:
            success, error = win_api.try_register_hotkey(win_api.HOTKEY_ID_TOGGLE, win_api.MOD_CONTROL, 0x70)
        self.assertTrue(success)
        self.assertIsNone(error)
        register.assert_called_once_with(
            None,
            win_api.HOTKEY_ID_TOGGLE,
            win_api.MOD_CONTROL | win_api.MOD_NOREPEAT,
            0x70,
        )

    def test_global_hotkey_hook_matches_bindings_and_ignores_auto_repeat(self):
        win_api._ACTIVE_HOTKEY_BINDINGS[(win_api.MOD_CONTROL, 0x70)] = win_api.HOTKEY_ID_TOGGLE
        fired = []
        hook = win_api.GlobalHotkeyHook(on_hotkey=fired.append)

        with mock.patch.object(win_api.user32, "CallNextHookEx", return_value=0), \
             mock.patch.object(hook, "_modifier_flags", return_value=win_api.MOD_CONTROL):
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYDOWN, self._vk_ptr(0x70))
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYDOWN, self._vk_ptr(0x70))
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYUP, self._vk_ptr(0x70))
        self.assertEqual(fired, [win_api.HOTKEY_ID_TOGGLE])

        with mock.patch.object(win_api.user32, "CallNextHookEx", return_value=0), \
             mock.patch.object(hook, "_modifier_flags", return_value=0):
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYDOWN, self._vk_ptr(0x70))
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYUP, self._vk_ptr(0x70))
        self.assertEqual(fired, [win_api.HOTKEY_ID_TOGGLE])

        with mock.patch.object(win_api.user32, "CallNextHookEx", return_value=0), \
             mock.patch.object(hook, "_modifier_flags", return_value=win_api.MOD_CONTROL):
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYDOWN, self._vk_ptr(0x70))
        self.assertEqual(fired, [win_api.HOTKEY_ID_TOGGLE, win_api.HOTKEY_ID_TOGGLE])

    @staticmethod
    def _vk_ptr(vk):
        data = win_api.KBDLLHOOKSTRUCT()
        data.vkCode = vk
        data.flags = 0
        return ctypes.pointer(data)

    def test_global_hotkey_hook_swallows_callback_errors(self):
        win_api._ACTIVE_HOTKEY_BINDINGS[(0, 0x70)] = win_api.HOTKEY_ID_TOGGLE

        def boom(_hid):
            raise RuntimeError("boom")

        hook = win_api.GlobalHotkeyHook(on_hotkey=boom)
        with mock.patch.object(win_api.user32, "CallNextHookEx", return_value=0), \
             mock.patch.object(hook, "_modifier_flags", return_value=0), \
             mock.patch.object(win_api, "log_exception") as log_exception:
            hook._keyboard_callback(win_api.HC_ACTION, win_api.WM_KEYDOWN, self._vk_ptr(0x70))
        log_exception.assert_called_once()

    def test_get_startup_command_points_to_gui_entry_when_not_frozen(self):
        with mock.patch.object(win_api.sys, "frozen", False, create=True):
            command = win_api.get_startup_command()
        self.assertIn("python", command.lower())
        self.assertIn("mouse_center_lock_gui.py", command)

    def test_resize_window_adjusts_for_window_frame(self):
        with mock.patch.object(win_api.user32, "GetWindowLongW", side_effect=[0, 0]), \
             mock.patch.object(win_api, "_restore_window_for_resize"), \
             mock.patch.object(win_api.user32, "GetMenu", return_value=0), \
             mock.patch.object(win_api.user32, "AdjustWindowRectEx", side_effect=lambda rect, *_args: setattr(rect._obj, "right", 210) or setattr(rect._obj, "bottom", 120) or 1), \
             mock.patch.object(win_api, "get_window_rect", return_value=(10, 20, 310, 220)), \
             mock.patch.object(win_api.user32, "SetWindowPos", return_value=1) as set_window_pos:
            self.assertTrue(win_api.resize_window(123, 200, 100))
        _, _, x, y, width, height, _ = set_window_pos.call_args[0]
        self.assertEqual((x, y, width, height), (10, 20, 210, 120))

    def test_get_centered_window_position_uses_adjusted_window_size(self):
        monitor_info = win_api.MONITORINFO()
        monitor_info.cbSize = 0
        monitor_info.rcWork.left = 0
        monitor_info.rcWork.top = 0
        monitor_info.rcWork.right = 1920
        monitor_info.rcWork.bottom = 1080

        def fill_monitor_info(_hmon, info_ptr):
            info_ptr._obj.cbSize = monitor_info.cbSize
            info_ptr._obj.rcWork.left = monitor_info.rcWork.left
            info_ptr._obj.rcWork.top = monitor_info.rcWork.top
            info_ptr._obj.rcWork.right = monitor_info.rcWork.right
            info_ptr._obj.rcWork.bottom = monitor_info.rcWork.bottom
            return 1

        with mock.patch.object(win_api.user32, "MonitorFromWindow", return_value=1), \
             mock.patch.object(win_api.user32, "GetMonitorInfoW", side_effect=fill_monitor_info), \
             mock.patch.object(win_api, "_get_adjusted_window_size", return_value=(210, 120)):
            self.assertEqual(
                win_api.get_centered_window_position(123, 200, 100, client_size=True),
                ((1920 - 210) // 2, (1080 - 120) // 2),
            )


if __name__ == "__main__":
    unittest.main()
