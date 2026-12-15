"""
Windows API helpers for MCL.
Provides cursor control, hotkey management, window information, and single instance detection.
"""
import atexit
import ctypes
import os
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any, Callable
import functools
from app_logging import log_exception, log_message

# --- Windows DLL references ---
user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# --- Constants ---
WM_HOTKEY = 0x0312

# Modifier keys
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# (mod_flags, vk) -> hotkey_id for the low-level keyboard hook fallback.
# RegisterHotKey only queues WM_HOTKEY to the thread message queue; games can
# suppress that (raw input RIDEV_NOHOTKEYS), while low-level hooks still see
# the physical key press.
_ACTIVE_HOTKEY_BINDINGS: Dict[Tuple[int, int], int] = {}

# Hotkey IDs
HOTKEY_ID_LOCK = 1
HOTKEY_ID_UNLOCK = 2
HOTKEY_ID_TOGGLE = 4
HOTKEY_ID_CLICKER_TOGGLE = 8

# System metrics
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
SM_CXSCREEN = 0
SM_CYSCREEN = 1

# Process access flags
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010

# SetWindowPos flags
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SW_RESTORE = 9

# MonitorFromWindow flags
MONITOR_DEFAULTTONEAREST = 2
GWL_STYLE = -16
GWL_EXSTYLE = -20

# Mouse event flags
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

# Hook constants
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010

# --- Hook API prototypes ---
# ctypes.windll defaults every return value to a 32-bit C int. That truncates
# 64-bit HMODULE/HHOOK values, so SetWindowsHookExW receives a bogus module
# handle and fails with ERROR_MOD_NOT_FOUND (126). Declare the pointer-sized
# signatures explicitly so low-level hooks can actually install.
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.CallNextHookEx.argtypes = [
    ctypes.c_void_p,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
]

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_MOUSEHWHEEL = 0x020E
VK_SPACE = 0x20
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_BACK = 0x08
VK_LBUTTON = 0x01
VK_DELETE = 0x2E
VK_INSERT = 0x2D
VK_HOME = 0x24
VK_END = 0x23
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_UP = 0x26
VK_DOWN = 0x28
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C


# --- Structures ---
class RECT(ctypes.Structure):
    """Windows RECT structure for cursor clipping."""
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MSG(ctypes.Structure):
    """Windows MSG structure for message handling."""
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class MONITORINFO(ctypes.Structure):
    """Windows MONITORINFO structure for monitor information."""
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", RECT),
    ]


class POINT(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class INPUTUNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", INPUTUNION),
    ]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT


# --- Single Instance Detection ---
_mutex_handle: Optional[int] = None
MUTEX_NAME = "Global\\MCL_SingleInstance"


def acquire_single_instance() -> bool:
    """
    Attempt to acquire a mutex to ensure only one instance runs.
    Returns True if this is the first instance, False if another instance exists.
    """
    global _mutex_handle
    
    # Create or open the mutex
    _mutex_handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    
    if _mutex_handle:
        # Check if another instance already has the mutex
        last_error = kernel32.GetLastError()
        ERROR_ALREADY_EXISTS = 183
        if last_error == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(_mutex_handle)
            _mutex_handle = None
            return False
        return True
    return False


def release_single_instance() -> None:
    """Release the single instance mutex."""
    global _mutex_handle
    if _mutex_handle:
        kernel32.ReleaseMutex(_mutex_handle)
        kernel32.CloseHandle(_mutex_handle)
        _mutex_handle = None


def bring_existing_instance_to_front() -> bool:
    """
    Legacy activation helper kept for backward compatibility.
    Use local-socket activation from the GUI entry point for robust behavior.
    """
    return False


# --- Cursor Control ---
def get_virtual_screen_center() -> Tuple[int, int]:
    """Get the center point of the virtual screen (all monitors combined)."""
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return x + w // 2, y + h // 2


def get_primary_screen_center() -> Tuple[int, int]:
    """Get the center point of the primary screen."""
    w = user32.GetSystemMetrics(SM_CXSCREEN)
    h = user32.GetSystemMetrics(SM_CYSCREEN)
    return w // 2, h // 2


def set_cursor_to(x: int, y: int) -> None:
    """Move the cursor to the specified position."""
    user32.SetCursorPos(int(x), int(y))


def clip_cursor_to_point(x: int, y: int) -> None:
    """Confine the cursor to a single pixel at (x, y)."""
    rect = RECT(x, y, x, y)
    if not user32.ClipCursor(ctypes.byref(rect)):
        raise ctypes.WinError()


def unclip_cursor() -> None:
    """Remove cursor clipping, allowing free movement."""
    if not user32.ClipCursor(None):
        raise ctypes.WinError()


def _release_cursor_clip_at_exit() -> None:
    """Best-effort clip release so a crash cannot leave the desktop locked."""
    try:
        user32.ClipCursor(None)
    except Exception:
        pass


atexit.register(_release_cursor_clip_at_exit)


def _send_input(inputs: List[INPUT]) -> bool:
    """Send one or more INPUT records through the standard Windows SendInput API."""
    if not inputs:
        return True
    array_type = INPUT * len(inputs)
    array = array_type(*inputs)
    sent = user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        log_message(f"SendInput sent {sent}/{len(inputs)} events (error {ctypes.get_last_error()})")
        return False
    return True


def _mouse_input(flags: int, mouse_data: int = 0, dx: int = 0, dy: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.union.mi = MOUSEINPUT(int(dx), int(dy), mouse_data, flags, 0, 0)
    return item


def _keyboard_input(vk: int, flags: int = 0) -> INPUT:
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.union.ki = KEYBDINPUT(vk, 0, flags, 0, 0)
    return item


def key_down_vk(vk: int) -> bool:
    """Press a virtual key using SendInput."""
    return bool(vk and _send_input([_keyboard_input(int(vk), 0)]))


def key_up_vk(vk: int) -> bool:
    """Release a virtual key using SendInput."""
    return bool(vk and _send_input([_keyboard_input(int(vk), KEYEVENTF_KEYUP)]))


def press_vk(vk: int) -> bool:
    """Press and release a virtual key using SendInput."""
    return bool(vk and _send_input([
        _keyboard_input(int(vk), 0),
        _keyboard_input(int(vk), KEYEVENTF_KEYUP),
    ]))


def press_key(key: str) -> bool:
    """Press and release a configured key name using SendInput."""
    vk = key_to_vk(key)
    return press_vk(vk or 0)


def click_mouse(button: str = "left") -> None:
    """Send a mouse click for the current cursor position using SendInput."""
    button_name = (button or "left").lower()
    if mouse_down(button_name) and mouse_up(button_name):
        return

    # Fallback for older systems or API failure.
    mouse_down_fallback(button_name)
    mouse_up_fallback(button_name)


def mouse_down(button: str = "left") -> bool:
    """Press a mouse button using SendInput."""
    button_name = (button or "left").lower()
    mouse_data = 0
    if button_name == "right":
        down_flag = MOUSEEVENTF_RIGHTDOWN
    elif button_name == "middle":
        down_flag = MOUSEEVENTF_MIDDLEDOWN
    elif button_name in ("x1", "back"):
        down_flag = MOUSEEVENTF_XDOWN
        mouse_data = XBUTTON1
    elif button_name in ("x2", "forward"):
        down_flag = MOUSEEVENTF_XDOWN
        mouse_data = XBUTTON2
    else:
        down_flag = MOUSEEVENTF_LEFTDOWN

    if _send_input([_mouse_input(down_flag, mouse_data)]):
        return True
    mouse_down_fallback(button_name)
    return False


def mouse_up(button: str = "left") -> bool:
    """Release a mouse button using SendInput."""
    button_name = (button or "left").lower()
    mouse_data = 0
    if button_name == "right":
        up_flag = MOUSEEVENTF_RIGHTUP
    elif button_name == "middle":
        up_flag = MOUSEEVENTF_MIDDLEUP
    elif button_name in ("x1", "back"):
        up_flag = MOUSEEVENTF_XUP
        mouse_data = XBUTTON1
    elif button_name in ("x2", "forward"):
        up_flag = MOUSEEVENTF_XUP
        mouse_data = XBUTTON2
    else:
        up_flag = MOUSEEVENTF_LEFTUP

    if _send_input([_mouse_input(up_flag, mouse_data)]):
        return True
    mouse_up_fallback(button_name)
    return False


def mouse_move_relative(dx: int, dy: int) -> bool:
    """Move the cursor by a relative offset using SendInput."""
    move_x = int(max(-32767, min(32767, int(dx or 0))))
    move_y = int(max(-32767, min(32767, int(dy or 0))))
    if move_x == 0 and move_y == 0:
        return True
    if _send_input([_mouse_input(MOUSEEVENTF_MOVE, 0, move_x, move_y)]):
        return True
    user32.mouse_event(MOUSEEVENTF_MOVE, move_x, move_y, 0, 0)
    return False


def mouse_scroll(delta: int = 120, *, horizontal: bool = False) -> bool:
    """Scroll the mouse wheel; positive values scroll up/right, negative down/left."""
    amount = int(max(-12000, min(12000, int(delta or 0))))
    if amount == 0:
        return True
    flag = MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL
    if _send_input([_mouse_input(flag, amount)]):
        return True
    user32.mouse_event(flag, 0, 0, amount, 0)
    return False


def mouse_down_fallback(button_name: str) -> None:
    """Fallback to mouse_event for button press."""
    mouse_data = 0
    if button_name == "right":
        down_flag = MOUSEEVENTF_RIGHTDOWN
    elif button_name == "middle":
        down_flag = MOUSEEVENTF_MIDDLEDOWN
    elif button_name in ("x1", "back"):
        down_flag = MOUSEEVENTF_XDOWN
        mouse_data = XBUTTON1
    elif button_name in ("x2", "forward"):
        down_flag = MOUSEEVENTF_XDOWN
        mouse_data = XBUTTON2
    else:
        down_flag = MOUSEEVENTF_LEFTDOWN
    user32.mouse_event(down_flag, 0, 0, mouse_data, 0)


def mouse_up_fallback(button_name: str) -> None:
    """Fallback to mouse_event for button release."""
    mouse_data = 0
    if button_name == "right":
        up_flag = MOUSEEVENTF_RIGHTUP
    elif button_name == "middle":
        up_flag = MOUSEEVENTF_MIDDLEUP
    elif button_name in ("x1", "back"):
        up_flag = MOUSEEVENTF_XUP
        mouse_data = XBUTTON1
    elif button_name in ("x2", "forward"):
        up_flag = MOUSEEVENTF_XUP
        mouse_data = XBUTTON2
    else:
        up_flag = MOUSEEVENTF_LEFTUP
    user32.mouse_event(up_flag, 0, 0, mouse_data, 0)


def is_primary_mouse_button_pressed() -> bool:
    """Return whether the primary mouse button is currently pressed."""
    return bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)


# --- Window Information ---
def get_active_window_info() -> Tuple[Optional[int], Optional[str]]:
    """
    Get the handle and title of the currently active window.
    Returns (hwnd, title) or (None, None) if no window is active.
    """
    hwnd = user32.GetForegroundWindow()
    if hwnd == 0:
        return None, None
    
    length = user32.GetWindowTextLengthW(hwnd)
    if length == 0:
        return hwnd, ""
    
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return hwnd, buffer.value


def get_window_center(hwnd: int) -> Optional[Tuple[int, int]]:
    """
    Get the center coordinates (x, y) of a specific window.
    Returns None if window handle is invalid or rect cannot be retrieved.
    """
    if not hwnd:
        return None
        
    rect = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        center_x = rect.left + (rect.right - rect.left) // 2
        center_y = rect.top + (rect.bottom - rect.top) // 2
        return center_x, center_y
    return None


def get_window_process_name(hwnd: int) -> Optional[str]:
    """Get the process name for a given window handle."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    return _get_process_name_for_pid(int(pid.value))


@functools.lru_cache(maxsize=512)
def _get_process_name_for_pid(pid: int) -> Optional[str]:
    """Cache process names by PID so recycled HWNDs cannot return a stale name."""
    handle = kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return None

    try:
        filename_buffer = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        if kernel32.QueryFullProcessImageNameW(handle, 0, filename_buffer, ctypes.byref(size)):
            return os.path.basename(filename_buffer.value)
    finally:
        kernel32.CloseHandle(handle)

    return None


def enumerate_visible_windows() -> List[Tuple[int, str, str]]:
    """
    Enumerate all visible windows with titles.
    Returns list of (hwnd, title, process_name) tuples.
    """
    windows = []
    
    def enum_callback(hwnd, lParam):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                title = buffer.value
                proc_name = get_window_process_name(hwnd) or "unknown.exe"
                windows.append((hwnd, title, proc_name))
        return True
    
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(enum_proc(enum_callback), 0)
    
    windows.sort(key=lambda x: x[1].lower())
    return windows


# --- Hotkey Management ---
def build_mod_flags(cfg: Dict[str, Any]) -> int:
    """Build modifier flags from a hotkey configuration dict."""
    mods = 0
    if cfg.get("modCtrl"):
        mods |= MOD_CONTROL
    if cfg.get("modAlt"):
        mods |= MOD_ALT
    if cfg.get("modShift"):
        mods |= MOD_SHIFT
    if cfg.get("modWin"):
        mods |= MOD_WIN
    return mods


def key_to_vk(key_str: str) -> Optional[int]:
    """
    Convert a key string to a virtual key code.
    Supports: A-Z, 0-9, F1-F24
    """
    s = (key_str or "").upper().strip()
    if not s:
        return None
    
    # Single letter A-Z
    if len(s) == 1 and 'A' <= s <= 'Z':
        return ord(s)
    
    # Single digit 0-9
    if len(s) == 1 and '0' <= s <= '9':
        return ord(s)
    
    # Function keys F1-F24
    if s.startswith('F') and s[1:].isdigit():
        n = int(s[1:])
        if 1 <= n <= 24:
            return 0x70 + (n - 1)

    extra_keys = {
        "SPACE": VK_SPACE,
        "TAB": VK_TAB,
        "ENTER": VK_RETURN,
        "BACKSPACE": VK_BACK,
        "DELETE": VK_DELETE,
        "INSERT": VK_INSERT,
        "HOME": VK_HOME,
        "END": VK_END,
        "PAGEUP": VK_PRIOR,
        "PAGEDOWN": VK_NEXT,
        "UP": VK_UP,
        "DOWN": VK_DOWN,
        "LEFT": VK_LEFT,
        "RIGHT": VK_RIGHT,
    }
    return extra_keys.get(s)


def vk_to_key(vk: int) -> Optional[str]:
    """Convert a virtual key code back to a key string."""
    # A-Z
    if 0x41 <= vk <= 0x5A:
        return chr(vk)
    # 0-9
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    # F1-F24
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x70 + 1}"
    extra_keys = {
        VK_CONTROL: "Ctrl",
        VK_MENU: "Alt",
        VK_SHIFT: "Shift",
        VK_LWIN: "Win",
        VK_RWIN: "Win",
        VK_SPACE: "Space",
        VK_TAB: "Tab",
        VK_RETURN: "Enter",
        VK_BACK: "Backspace",
        VK_DELETE: "Delete",
        VK_INSERT: "Insert",
        VK_HOME: "Home",
        VK_END: "End",
        VK_PRIOR: "PageUp",
        VK_NEXT: "PageDown",
        VK_UP: "Up",
        VK_DOWN: "Down",
        VK_LEFT: "Left",
        VK_RIGHT: "Right",
    }
    if vk in extra_keys:
        return extra_keys[vk]
    return None


def format_hotkey_display(cfg: Dict[str, Any]) -> str:
    """Format a hotkey configuration for display (e.g., 'Ctrl+Alt+L')."""
    parts = []
    if cfg.get("modCtrl"):
        parts.append("Ctrl")
    if cfg.get("modAlt"):
        parts.append("Alt")
    if cfg.get("modShift"):
        parts.append("Shift")
    if cfg.get("modWin"):
        parts.append("Win")
    parts.append(cfg.get("key", "?"))
    return "+".join(parts)


def try_register_hotkey(hotkey_id: int, mod_flags: int, vk: int) -> Tuple[bool, Optional[str]]:
    """
    Try to register a hotkey.
    Returns (success, error_message).
    """
    if not vk:
        return False, "Invalid key"
    
    if user32.RegisterHotKey(None, hotkey_id, mod_flags | MOD_NOREPEAT, vk):
        return True, None
    
    error_code = kernel32.GetLastError()
    if error_code == 1409:  # ERROR_HOTKEY_ALREADY_REGISTERED
        return False, "Hotkey already in use by another application"
    return False, f"Failed to register hotkey (error {error_code})"


def _resolve_active_clicker_profile(settings_data: Dict[str, Any]) -> Dict[str, Any]:
    """Resolve the active clicker profile directly from stored profile data."""
    active_id = settings_data.get("activeClickerProfileId")
    profiles = settings_data.get("clickerProfiles", [])
    if isinstance(profiles, list):
        for profile in profiles:
            if isinstance(profile, dict) and profile.get("id") == active_id:
                return profile
        for profile in profiles:
            if isinstance(profile, dict):
                return profile
    active_profile = settings_data.get("clickerActiveProfile")
    if isinstance(active_profile, dict):
        return active_profile
    clicker = settings_data.get("clicker")
    if isinstance(clicker, dict):
        return clicker
    return {}


def _detect_duplicate_hotkeys(specs: List[Tuple[int, Dict[str, Any]]]) -> List[str]:
    """Detect duplicate hotkeys inside the app config before calling RegisterHotKey."""
    seen: Dict[Tuple[int, int], str] = {}
    errors: List[str] = []
    for _hotkey_id, spec in specs:
        mods = build_mod_flags(spec)
        vk = key_to_vk(spec.get("key", ""))
        if vk is None:
            continue
        combo = (mods, vk)
        display = format_hotkey_display(spec)
        if combo in seen:
            errors.append(f"{display}: Duplicates another app hotkey setting ({seen[combo]})")
            continue
        seen[combo] = display
    return errors


def _build_hotkey_specs(settings_data: Dict[str, Any]) -> List[Tuple[int, Dict[str, Any]]]:
    """Collect the hotkey specs the app wants to register."""
    hk = settings_data.get("hotkeys", {})
    if not isinstance(hk, dict):
        hk = {}
    active_profile = _resolve_active_clicker_profile(settings_data)
    active_triggers = active_profile.get("triggers", {})
    if not isinstance(active_triggers, dict):
        active_triggers = {}
    clicker_toggle_spec = (
        active_triggers.get("toggleHotkey", active_profile.get("hotkeyToggle", {}))
        if active_triggers.get("mode", "toggle") == "toggle"
        else {"key": ""}
    )
    # Lock and unlock are intentionally not bound: a single toggle hotkey covers both.
    return [
        (HOTKEY_ID_TOGGLE, hk.get("toggle", {})),
        (HOTKEY_ID_CLICKER_TOGGLE, clicker_toggle_spec),
    ]


def validate_hotkeys(settings_data: Dict[str, Any]) -> List[str]:
    """Return duplicate-hotkey errors without touching current registrations."""
    return _detect_duplicate_hotkeys(_build_hotkey_specs(settings_data))


def register_hotkeys(settings_data: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    Register all hotkeys from settings.
    Returns (all_success, list_of_errors).
    """
    errors: List[str] = []
    specs = _build_hotkey_specs(settings_data)

    errors.extend(_detect_duplicate_hotkeys(specs))
    if errors:
        _ACTIVE_HOTKEY_BINDINGS.clear()
        return False, errors

    bindings: Dict[Tuple[int, int], int] = {}
    for hotkey_id, spec in specs:
        mods = build_mod_flags(spec)
        vk = key_to_vk(spec.get("key", ""))
        if vk is None:
            continue
        success, error = try_register_hotkey(hotkey_id, mods, vk)
        if not success:
            errors.append(f"{format_hotkey_display(spec)}: {error}")
        else:
            bindings[(mods, vk)] = hotkey_id

    _ACTIVE_HOTKEY_BINDINGS.clear()
    _ACTIVE_HOTKEY_BINDINGS.update(bindings)

    return len(errors) == 0, errors


def unregister_hotkeys() -> None:
    """Unregister all hotkeys."""
    user32.UnregisterHotKey(None, HOTKEY_ID_LOCK)
    user32.UnregisterHotKey(None, HOTKEY_ID_UNLOCK)
    user32.UnregisterHotKey(None, HOTKEY_ID_TOGGLE)
    user32.UnregisterHotKey(None, HOTKEY_ID_CLICKER_TOGGLE)
    _ACTIVE_HOTKEY_BINDINGS.clear()


LowLevelKeyboardProc = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
)
LowLevelMouseProc = ctypes.WINFUNCTYPE(
    wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
)


class GlobalInputListener:
    """Low-level keyboard and mouse listener for hold-to-click triggers."""

    def __init__(
        self,
        on_key_event: Optional[Callable[[str, bool], None]] = None,
        on_mouse_event: Optional[Callable[[str, bool], None]] = None,
    ):
        self.on_key_event = on_key_event
        self.on_mouse_event = on_mouse_event
        self._keyboard_hook = None
        self._mouse_hook = None
        self._keyboard_proc = LowLevelKeyboardProc(self._keyboard_callback)
        self._mouse_proc = LowLevelMouseProc(self._mouse_callback)

    def start(self) -> bool:
        """Install global keyboard and mouse hooks."""
        module = kernel32.GetModuleHandleW(None)
        keyboard_proc = ctypes.cast(self._keyboard_proc, ctypes.c_void_p)
        mouse_proc = ctypes.cast(self._mouse_proc, ctypes.c_void_p)
        self._keyboard_hook = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, keyboard_proc, module, 0
        )
        self._mouse_hook = user32.SetWindowsHookExW(
            WH_MOUSE_LL, mouse_proc, module, 0
        )
        if not (self._keyboard_hook and self._mouse_hook):
            log_message(
                "GlobalInputListener: hook install failed "
                f"error={kernel32.GetLastError()} keyboard={bool(self._keyboard_hook)} "
                f"mouse={bool(self._mouse_hook)}"
            )
            self.stop()
            return False
        return True

    def stop(self) -> None:
        """Remove installed hooks."""
        if self._keyboard_hook:
            user32.UnhookWindowsHookEx(self._keyboard_hook)
            self._keyboard_hook = None
        if self._mouse_hook:
            user32.UnhookWindowsHookEx(self._mouse_hook)
            self._mouse_hook = None

    def _keyboard_callback(self, code, w_param, l_param):
        if code == HC_ACTION and self.on_key_event:
            data = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if data.flags & LLKHF_INJECTED:
                return user32.CallNextHookEx(self._keyboard_hook, code, w_param, l_param)
            key_name = vk_to_key(data.vkCode)
            if key_name:
                is_pressed = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                is_released = w_param in (WM_KEYUP, WM_SYSKEYUP)
                if is_pressed or is_released:
                    self.on_key_event(key_name, is_pressed)
        return user32.CallNextHookEx(self._keyboard_hook, code, w_param, l_param)

    def _mouse_callback(self, code, w_param, l_param):
        if code == HC_ACTION and self.on_mouse_event:
            data = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if data.flags & LLMHF_INJECTED:
                return user32.CallNextHookEx(self._mouse_hook, code, w_param, l_param)
            button_name = None
            is_pressed = False

            if w_param == WM_LBUTTONDOWN:
                button_name = "left"
                is_pressed = True
            elif w_param == WM_LBUTTONUP:
                button_name = "left"
            elif w_param == WM_RBUTTONDOWN:
                button_name = "right"
                is_pressed = True
            elif w_param == WM_RBUTTONUP:
                button_name = "right"
            elif w_param == WM_MBUTTONDOWN:
                button_name = "middle"
                is_pressed = True
            elif w_param == WM_MBUTTONUP:
                button_name = "middle"
            elif w_param in (WM_XBUTTONDOWN, WM_XBUTTONUP):
                xbutton = (data.mouseData >> 16) & 0xFFFF
                if xbutton == XBUTTON1:
                    button_name = "x1"
                elif xbutton == XBUTTON2:
                    button_name = "x2"
                is_pressed = w_param == WM_XBUTTONDOWN

            if button_name:
                self.on_mouse_event(button_name, is_pressed)

        return user32.CallNextHookEx(self._mouse_hook, code, w_param, l_param)


class GlobalHotkeyHook:
    """Low-level keyboard hook that fires registered app hotkeys.

    RegisterHotKey only posts WM_HOTKEY to the thread message queue. Some games
    (e.g. titles registering raw input with RIDEV_NOHOTKEYS) swallow those
    messages, so the hotkey silently stops working there while low-level hooks
    still see the physical key press. This hook matches key presses against the
    active RegisterHotKey bindings and invokes on_hotkey(hotkey_id).

    The callback runs inside the Windows hook procedure, so it must stay short;
    callers should defer real work to the UI thread.
    """

    def __init__(self, on_hotkey: Optional[Callable[[int], None]] = None):
        self.on_hotkey = on_hotkey
        self._hook = None
        self._proc = LowLevelKeyboardProc(self._keyboard_callback)
        self._keys_down: set = set()

    def start(self) -> bool:
        """Install the low-level keyboard hook."""
        if self._hook:
            return True
        module = kernel32.GetModuleHandleW(None)
        proc = ctypes.cast(self._proc, ctypes.c_void_p)
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, proc, module, 0)
        if not self._hook:
            log_message(
                "GlobalHotkeyHook: hook install failed "
                f"error={kernel32.GetLastError()}"
            )
            self.stop()
            return False
        self._keys_down.clear()
        return True

    def stop(self) -> None:
        """Remove the installed hook."""
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        self._keys_down.clear()

    @staticmethod
    def _modifier_flags() -> int:
        mods = 0
        if user32.GetAsyncKeyState(VK_CONTROL) & 0x8000:
            mods |= MOD_CONTROL
        if user32.GetAsyncKeyState(VK_MENU) & 0x8000:
            mods |= MOD_ALT
        if user32.GetAsyncKeyState(VK_SHIFT) & 0x8000:
            mods |= MOD_SHIFT
        if (user32.GetAsyncKeyState(VK_LWIN) | user32.GetAsyncKeyState(VK_RWIN)) & 0x8000:
            mods |= MOD_WIN
        return mods

    def _keyboard_callback(self, code, w_param, l_param):
        if code == HC_ACTION:
            try:
                data = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                vk = int(data.vkCode)
                if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    if vk not in self._keys_down:
                        self._keys_down.add(vk)
                        hotkey_id = _ACTIVE_HOTKEY_BINDINGS.get(
                            (self._modifier_flags(), vk)
                        )
                        if hotkey_id is not None and self.on_hotkey:
                            self.on_hotkey(hotkey_id)
                elif w_param in (WM_KEYUP, WM_SYSKEYUP):
                    self._keys_down.discard(vk)
            except Exception as exc:
                log_exception("GlobalHotkeyHook callback failed", exc)
        return user32.CallNextHookEx(self._hook, code, w_param, l_param)


# --- Startup Management ---
def get_startup_registry_key():
    """Get the Windows registry key for startup programs."""
    import winreg
    return winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Run",
        0,
        winreg.KEY_ALL_ACCESS
    )


def is_startup_enabled() -> bool:
    """Check if the application is set to run at startup."""
    import winreg
    try:
        key = get_startup_registry_key()
        try:
            winreg.QueryValueEx(key, "MCL")
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception as exc:
        log_exception("Failed to query startup registry state", exc)
        return False


def get_startup_command() -> str:
    """Build the command line used for the startup registry entry."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'

    gui_entry = Path(__file__).resolve().with_name("mouse_center_lock_gui.py")
    if gui_entry.exists():
        return f'"{Path(sys.executable).resolve()}" "{gui_entry}"'

    fallback_entry = Path(sys.argv[0]).resolve()
    return f'"{Path(sys.executable).resolve()}" "{fallback_entry}"'


def set_startup_enabled(enabled: bool) -> Tuple[bool, Optional[str]]:
    """
    Enable or disable running at startup.
    Returns (success, error_message).
    """
    import winreg
    
    try:
        key = get_startup_registry_key()
        try:
            if enabled:
                command = get_startup_command()
                winreg.SetValueEx(key, "MCL", 0, winreg.REG_SZ, command)
                log_message(f"Updated startup registry entry: enabled -> {command}")
            else:
                try:
                    winreg.DeleteValue(key, "MCL")
                except FileNotFoundError:
                    pass
                log_message("Updated startup registry entry: disabled")
            return True, None
        finally:
            winreg.CloseKey(key)
    except Exception as exc:
        log_exception("Failed to update startup registry entry", exc)
        return False, str(exc)


# --- Window Resize & Center ---

def get_window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """
    Get the bounding rectangle of a window.
    Returns (left, top, right, bottom) or None if failed.
    """
    rect = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return rect.left, rect.top, rect.right, rect.bottom
    return None


def get_window_client_size(hwnd: int) -> Optional[Tuple[int, int]]:
    """Get the client-area size of a window."""
    rect = RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.right - rect.left, rect.bottom - rect.top


def _get_adjusted_window_size(hwnd: int, client_width: int, client_height: int) -> Optional[Tuple[int, int]]:
    """Convert a desired client size into a full window size for the target HWND."""
    style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    has_menu = bool(user32.GetMenu(hwnd))
    rect = RECT(0, 0, int(client_width), int(client_height))
    adjust_for_dpi = getattr(user32, "AdjustWindowRectExForDpi", None)
    if adjust_for_dpi is not None:
        try:
            dpi = user32.GetDpiForWindow(hwnd)
            if adjust_for_dpi(ctypes.byref(rect), style, has_menu, ex_style, dpi):
                return rect.right - rect.left, rect.bottom - rect.top
        except Exception:
            pass
    if user32.AdjustWindowRectEx(ctypes.byref(rect), style, has_menu, ex_style):
        return rect.right - rect.left, rect.bottom - rect.top
    return None


def _restore_window_for_resize(hwnd: int) -> None:
    """Restore minimized/maximized windows before applying a manual resize."""
    try:
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
    except Exception:
        pass


def get_centered_window_position(
    hwnd: int,
    width: int,
    height: int,
    *,
    client_size: bool = False,
) -> Optional[Tuple[int, int]]:
    """
    Calculate the top-left position needed to center a window on its current monitor.
    Width and height can be either full window size or client-area size.
    """
    if not hwnd:
        return None

    target_width = int(width)
    target_height = int(height)
    if client_size:
        adjusted = _get_adjusted_window_size(hwnd, width, height)
        if adjusted is not None:
            target_width, target_height = adjusted

    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return None

    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None

    work = mi.rcWork
    work_w = work.right - work.left
    work_h = work.bottom - work.top
    new_x = work.left + (work_w - target_width) // 2
    new_y = work.top + (work_h - target_height) // 2
    return new_x, new_y


def resize_window(hwnd: int, width: int, height: int, move_to: Optional[Tuple[int, int]] = None) -> bool:
    """
    Resize a window to the specified width and height.
    If move_to is provided as (x, y), also move the window to that position.
    Returns True if successful.
    """
    if not hwnd:
        return False
    _restore_window_for_resize(hwnd)
    adjusted = _get_adjusted_window_size(hwnd, width, height)
    if adjusted is not None:
        width, height = adjusted

    if move_to is not None:
        x, y = move_to
        return bool(user32.SetWindowPos(
            hwnd, 0, x, y, width, height,
            SWP_NOZORDER | SWP_NOACTIVATE
        ))
    else:
        rect = get_window_rect(hwnd)
        if rect is None:
            return False
        return bool(user32.SetWindowPos(
            hwnd, 0, rect[0], rect[1], width, height,
            SWP_NOZORDER | SWP_NOACTIVATE
        ))


def center_window_on_screen(hwnd: int) -> bool:
    """
    Center a window on the monitor it is currently on.
    Uses the monitor's work area (excludes taskbar).
    Returns True if successful.
    """
    if not hwnd:
        return False

    rect = get_window_rect(hwnd)
    if rect is None:
        return False

    move_to = get_centered_window_position(
        hwnd,
        rect[2] - rect[0],
        rect[3] - rect[1],
        client_size=False,
    )
    if move_to is None:
        return False
    new_x, new_y = move_to

    return bool(user32.SetWindowPos(
        hwnd, 0, new_x, new_y, 0, 0,
        SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOSIZE
    ))
