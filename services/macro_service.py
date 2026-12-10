"""
Mouse macro runtime service.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Set

from PySide6 import QtCore

from app_logging import log_exception, log_message
from app_paths import APP_DIR, RUN_DIR
from services.action_scheduler import ActionScheduler
from services.macro_runtime import MacroActionExecutor
from services.macro_schema import MOUSE_BUTTON_ALIASES
from services.input_service import InputService
from services.sound_service import SoundPlayer
from win_api import GlobalInputListener, key_to_vk, user32


MODIFIER_VKS = {
    "modCtrl": 0x11,
    "modAlt": 0x12,
    "modShift": 0x10,
    "modWin": 0x5B,
}

MOUSE_BUTTON_VKS = {
    "left": 0x01,
    "right": 0x02,
    "middle": 0x04,
    "x1": 0x05,
    "x2": 0x06,
}


def resolve_macro_config_path(file_path: str) -> Path:
    """Resolve macro JSON paths against run/app dirs for packaged presets."""
    raw = str(file_path or "").strip()
    if not raw:
        return Path("")
    path = Path(raw)
    if path.is_absolute():
        return path
    for base in (RUN_DIR, APP_DIR):
        candidate = Path(base) / path
        if candidate.exists():
            return candidate
    return path


class MouseMacroService(QtCore.QObject):
    """Execute configured mouse/key combo macro rules from global input events.

    Rules primarily use ``holdMouseButton`` + ``pressMouseButton``. For advanced
    JSON files, ``holdKey`` + ``pressKey`` is also accepted. Toggle rules may
    use ``toggleOnKey``/``toggleOffKey`` (or mouse-button variants) for strict
    one-way enable/disable controls; when omitted, the legacy hold trigger keeps
    acting as a same-key toggle. ``triggerMode`` can be ``hold``, ``toggle``,
    ``holdLoop`` or ``toggleLoop``. Press/release edges are tracked so holding A
    and repeatedly pressing B repeatedly fires the rule; loop modes repeat the
    action stream until their stop condition.
    """

    inputEvent = QtCore.Signal(str, str, bool)
    stateChanged = QtCore.Signal()

    def __init__(
        self,
        *,
        get_config: Callable[[], Dict[str, Any]],
        input_listener_factory: Callable[..., GlobalInputListener] = GlobalInputListener,
        input_service: InputService | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._get_config = get_config
        self._input_service = input_service or InputService()
        self._action_executor = MacroActionExecutor(input_service=self._input_service)
        self._sound_player = SoundPlayer(self)
        self._runtime_enabled = False
        self._last_active_state = False
        self._pressed_mouse_buttons: Set[str] = set()
        self._pressed_keys: Set[str] = set()
        self._active_rule_keys: Set[str] = set()
        self._executing = False
        self._cancel_requested = False
        self._current_rule: Dict[str, Any] | None = None
        self._current_rule_key = ""
        self._held_output_keys: list[str] = []
        self._held_output_mouse_buttons: list[str] = []
        self._last_rule_fire_at: dict[str, float] = {}
        self._toggled_rule_ids: Set[str] = set()
        self._loop_rule: Dict[str, Any] | None = None
        self._loop_rule_id = ""
        self._loop_rule_key = ""
        self._loop_stop_requested = False
        self._force_cancel_requested = False
        self._rules_cache_key = None
        self._rules_cache: List[Dict[str, Any]] = []
        self._input_listener = input_listener_factory(
            on_key_event=self._emit_key_event,
            on_mouse_event=self._emit_mouse_event,
        )
        # Queued on purpose: the emitter runs inside a low-level input hook and
        # Windows holds all input until it returns. Panic handling injects key
        # releases, so running it inline froze the mouse/keyboard for the hook
        # timeout whenever a macro fired.
        self.inputEvent.connect(
            self._on_global_input_event, QtCore.Qt.ConnectionType.QueuedConnection
        )
        self._hook_mode_active = False
        log_message("MouseMacroService initialized")

        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.timeout.connect(self._poll_input_state)
        self._loop_timer = QtCore.QTimer(self)
        self._loop_timer.setInterval(1)
        self._loop_timer.timeout.connect(self._run_loop_tick)
        self.sync_runtime()

    def stop(self) -> None:
        """Remove global hooks and stop polling."""
        log_message("MouseMacroService stopping")
        self._stop_loop_rule("service_stopping")
        self._poll_timer.stop()
        self._input_listener.stop()
        self._runtime_enabled = False
        self._notify_active_state_changed()

    @property
    def is_active(self) -> bool:
        """Return whether a macro is actively armed/executing/looping."""
        return bool(
            self._runtime_enabled
            and (
                self._executing
                or self._loop_timer.isActive()
                or self._loop_rule is not None
                or bool(self._toggled_rule_ids)
            )
        )

    def _notify_active_state_changed(self) -> None:
        """Emit stateChanged only when the visible macro active state changes."""
        active = self.is_active
        if active == self._last_active_state:
            return
        self._last_active_state = active
        self.stateChanged.emit()

    def sync_runtime(self) -> None:
        """Apply current runtime state and keep polling as a hook fallback."""
        config = self._get_config()
        log_message(
            f"MouseMacroService sync: enabled={bool(config.get('enabled', False))} "
            f"source={config.get('source')} configFile={config.get('configFile', '')}"
        )
        if not config.get("enabled", False):
            if self._runtime_enabled:
                self._sound_player.play_event(config.get("sound", {}).get("stop", {}))
                self._runtime_enabled = False
                self._notify_active_state_changed()
            self._poll_timer.stop()
            self._input_listener.stop()
            if self._hook_mode_active:
                log_message("MouseMacroService input hooks stopped: macros disabled")
            self._hook_mode_active = False
            self._pressed_mouse_buttons.clear()
            self._pressed_keys.clear()
            self._active_rule_keys.clear()
            self._toggled_rule_ids.clear()
            self._stop_loop_rule("macros_disabled")
            return
        if not self._hook_mode_active:
            self._hook_mode_active = self._input_listener.start()
            log_message(f"MouseMacroService input hooks started: hook_mode={self._hook_mode_active}")
            if not self._hook_mode_active:
                self._input_listener.stop()
        if not self._runtime_enabled:
            self._runtime_enabled = True
            self._sound_player.play_event(config.get("sound", {}).get("start", {}))
            self._notify_active_state_changed()
        if not self._poll_timer.isActive():
            self._poll_timer.start(12)
            log_message("MouseMacroService polling fallback active: interval=12ms")

    def play_sound_preview(self, sound_config: Dict[str, Any]) -> None:
        """Preview a macro sound selection."""
        self._sound_player.play_event(sound_config)

    def _emit_key_event(self, key_name: str, is_pressed: bool) -> None:
        """Bridge low-level keyboard input into the Qt thread."""
        if not self._runtime_enabled or not self._get_config().get("enabled", False):
            return
        normalized = self._normalize_input_name("key", key_name)
        if is_pressed and self._panic_hotkey_matches(normalized):
            # Flag only: no file I/O or injected input while inside the hook.
            self._force_cancel_requested = True
            self._cancel_requested = True
            self._loop_stop_requested = True
        self.inputEvent.emit("key", key_name, is_pressed)

    def _emit_mouse_event(self, button_name: str, is_pressed: bool) -> None:
        """Bridge low-level mouse input into the Qt thread."""
        if not self._runtime_enabled or not self._get_config().get("enabled", False):
            return
        self.inputEvent.emit("mouse", button_name, is_pressed)

    def _on_global_input_event(self, event_type: str, name: str, is_pressed: bool) -> None:
        """Track input state and fire matching rules on press edges."""
        if not self._runtime_enabled or not self._get_config().get("enabled", False):
            return
        normalized = self._normalize_input_name(event_type, name)
        if not normalized:
            return
        if event_type == "key" and is_pressed and self._panic_hotkey_matches(normalized):
            self._request_panic_stop("panic_hotkey")
            return
        if self._executing:
            if (
                not is_pressed
                and self._current_rule
                and self._current_rule.get("cancelOnHoldRelease")
                and self._current_rule_cancel_matches(event_type, normalized)
            ):
                self._cancel_requested = True
                log_message(f"MouseMacro cancellation requested during execution: {self._current_rule_key}")
            return

        target_set = self._pressed_mouse_buttons if event_type == "mouse" else self._pressed_keys
        if is_pressed:
            was_pressed = normalized in target_set
            target_set.add(normalized)
            if not was_pressed:
                log_message(f"MouseMacro input down: type={event_type} name={normalized}")
                self._handle_toggle_rules(event_type, normalized)
                self._handle_loop_press_rules(event_type, normalized)
                self._fire_matching_rules(event_type, normalized)
        else:
            target_set.discard(normalized)
            log_message(f"MouseMacro input up: type={event_type} name={normalized}")
            suffix = f":{event_type}:{normalized}"
            self._active_rule_keys = {key for key in self._active_rule_keys if not key.endswith(suffix)}
            self._handle_loop_release_rules(event_type, normalized)

    def _normalize_input_name(self, event_type: str, name: str) -> str:
        """Normalize mouse aliases and key names used by hooks/config files."""
        raw = str(name or "").strip().lower()
        if not raw:
            return ""
        if event_type == "mouse":
            return MOUSE_BUTTON_ALIASES.get(raw, raw)
        if event_type == "key":
            return raw
        return ""

    def _load_rules(self, config: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Load macro rules from builder config or an external JSON file."""
        if not config.get("enabled", False):
            return []
        if config.get("source") != "file":
            rules = config.get("rules", [])
            return rules if isinstance(rules, list) else []

        file_path = str(config.get("configFile", "") or "").strip()
        if not file_path:
            cache_key = ("file", "")
            if self._rules_cache_key != cache_key:
                log_message("MouseMacro external file source selected but configFile is empty")
                self._rules_cache_key = cache_key
                self._rules_cache = []
            return []

        path = resolve_macro_config_path(file_path)
        try:
            stat = path.stat()
            cache_key = ("file", str(path), stat.st_mtime_ns, stat.st_size)
        except Exception as exc:
            cache_key = ("file-error", str(path), str(exc))
            if self._rules_cache_key != cache_key:
                log_exception(f"MouseMacro external JSON is not accessible: {file_path}", exc)
                self._rules_cache_key = cache_key
                self._rules_cache = []
            return []

        if self._rules_cache_key == cache_key:
            return self._rules_cache

        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            self._rules_cache_key = cache_key
            self._rules_cache = []
            log_exception(f"MouseMacro failed to load external JSON: {file_path}", exc)
            return []

        if isinstance(payload, list):
            rules = payload
        elif isinstance(payload, dict):
            rules = payload.get("rules", [])
        else:
            rules = []

        if not isinstance(rules, list):
            rules = []
        self._rules_cache_key = cache_key
        self._rules_cache = rules
        log_message(f"MouseMacro loaded external JSON rules: file={file_path} count={len(rules)}")
        return self._rules_cache

    def _rule_press_target(self, rule: Dict[str, Any]) -> tuple[str, str]:
        """Return (event_type, normalized_name) for a rule trigger press."""
        if "pressKey" in rule:
            return "key", self._normalize_input_name("key", str(rule.get("pressKey", "")))
        return "mouse", self._normalize_input_name("mouse", str(rule.get("pressMouseButton", "")))

    def _rule_hold_target(self, rule: Dict[str, Any]) -> tuple[str, str]:
        """Return (event_type, normalized_name) for a rule hold input."""
        if "holdKey" in rule:
            return "key", self._normalize_input_name("key", str(rule.get("holdKey", "")))
        if "holdMouseButton" in rule:
            return "mouse", self._normalize_input_name("mouse", str(rule.get("holdMouseButton", "")))
        return "", ""

    def _rule_named_input_target(
        self,
        rule: Dict[str, Any],
        *,
        key_field: str,
        mouse_field: str,
    ) -> tuple[str, str]:
        """Return an optional explicit key/mouse target from a rule field pair."""
        if key_field in rule:
            name = self._normalize_input_name("key", str(rule.get(key_field, "")))
            return ("key", name) if name else ("", "")
        if mouse_field in rule:
            name = self._normalize_input_name("mouse", str(rule.get(mouse_field, "")))
            return ("mouse", name) if name else ("", "")
        return "", ""

    def _rule_toggle_on_target(self, rule: Dict[str, Any]) -> tuple[str, str]:
        """Return the explicit one-way enable target, falling back to legacy hold."""
        target = self._rule_named_input_target(
            rule,
            key_field="toggleOnKey",
            mouse_field="toggleOnMouseButton",
        )
        return target if target != ("", "") else self._rule_hold_target(rule)

    def _rule_toggle_off_target(self, rule: Dict[str, Any]) -> tuple[str, str]:
        """Return the explicit one-way disable target, falling back to enable target."""
        target = self._rule_named_input_target(
            rule,
            key_field="toggleOffKey",
            mouse_field="toggleOffMouseButton",
        )
        return target if target != ("", "") else self._rule_toggle_on_target(rule)

    def _rule_hold_is_pressed(self, rule: Dict[str, Any], rule_id: str, _event_type: str) -> bool:
        """Return whether the hold side of a rule is currently pressed.

        Hold and press may be different input types, e.g. holdKey=Alt +
        pressMouseButton=left. Prefer explicit holdKey when present; otherwise
        use holdMouseButton.
        """
        if str(rule.get("triggerMode", "hold") or "hold").lower() in {"toggle", "toggleloop"}:
            return rule_id in self._toggled_rule_ids
        hold_type, hold_name = self._rule_hold_target(rule)
        if not hold_type or not hold_name:
            return True
        if hold_type == "key":
            return bool(hold_name and hold_name in self._pressed_keys)
        return bool(hold_name and hold_name in self._pressed_mouse_buttons)

    def _rule_press_is_pressed(self, rule: Dict[str, Any]) -> bool:
        """Return whether the press side of a rule is currently held down."""
        press_type, press_name = self._rule_press_target(rule)
        if not press_type or not press_name:
            return False
        if press_type == "key":
            return press_name in self._pressed_keys
        return press_name in self._pressed_mouse_buttons

    def _current_rule_cancel_matches(self, event_type: str, normalized: str) -> bool:
        """Return whether an input release should cancel the current interruptible rule."""
        if not self._current_rule:
            return False
        press_type, press_name = self._rule_press_target(self._current_rule)
        hold_type, hold_name = self._rule_hold_target(self._current_rule)
        if hold_type and hold_name and (event_type, normalized) == (hold_type, hold_name):
            return True
        if self._current_rule.get("cancelOnPressRelease"):
            return (event_type, normalized) == (press_type, press_name)
        return False

    def _handle_toggle_rules(self, event_type: str, normalized: str) -> None:
        """Arm/disarm toggle-mode rules on their configured trigger edge."""
        config = self._get_config()
        for index, rule in enumerate(self._load_rules(config)):
            if not isinstance(rule, dict) or not rule.get("enabled", False):
                continue
            trigger_mode = str(rule.get("triggerMode", "hold") or "hold").lower()
            if trigger_mode not in {"toggle", "toggleloop"}:
                continue
            toggle_on_type, toggle_on_name = self._rule_toggle_on_target(rule)
            toggle_off_type, toggle_off_name = self._rule_toggle_off_target(rule)
            if (event_type, normalized) not in {
                (toggle_on_type, toggle_on_name),
                (toggle_off_type, toggle_off_name),
            }:
                continue
            rule_id = str(rule.get("id") or index)
            is_armed = rule_id in self._toggled_rule_ids
            if is_armed and (event_type, normalized) == (toggle_off_type, toggle_off_name):
                self._toggled_rule_ids.discard(rule_id)
                log_message(f"MouseMacro toggle off: id={rule_id} trigger={event_type}:{normalized}")
                if trigger_mode == "toggleloop":
                    self._stop_loop_rule("toggle_off")
                if self._executing and self._current_rule and str(self._current_rule.get("id") or "") == rule_id:
                    self._cancel_requested = True
                    log_message(f"MouseMacro toggle-off cancellation requested: {self._current_rule_key}")
                self._notify_active_state_changed()
                continue
            if not is_armed and (event_type, normalized) == (toggle_on_type, toggle_on_name):
                self._toggled_rule_ids.add(rule_id)
                log_message(f"MouseMacro toggle on: id={rule_id} trigger={event_type}:{normalized}")
                if trigger_mode == "toggleloop":
                    self._start_loop_rule(rule, rule_id, event_type, normalized)
                self._notify_active_state_changed()
                continue
            if is_armed and (event_type, normalized) == (toggle_on_type, toggle_on_name):
                log_message(f"MouseMacro toggle already on: id={rule_id} trigger={event_type}:{normalized}")

    def _rule_is_armed(self, rule: Dict[str, Any], rule_id: str) -> bool:
        return str(rule.get("triggerMode", "hold") or "hold").lower() not in {"toggle", "toggleloop"} or rule_id in self._toggled_rule_ids

    def _handle_loop_press_rules(self, event_type: str, normalized: str) -> None:
        """Start hold-loop rules when their hold trigger is pressed."""
        config = self._get_config()
        for index, rule in enumerate(self._load_rules(config)):
            if not isinstance(rule, dict) or not rule.get("enabled", False):
                continue
            if str(rule.get("triggerMode", "hold") or "hold").lower() != "holdloop":
                continue
            hold_type, hold_name = self._rule_hold_target(rule)
            if (event_type, normalized) != (hold_type, hold_name):
                continue
            rule_id = str(rule.get("id") or index)
            self._start_loop_rule(rule, rule_id, event_type, normalized)

    def _handle_loop_release_rules(self, event_type: str, normalized: str) -> None:
        """Stop hold-loop rules when their hold trigger is released."""
        if not self._loop_rule:
            return
        if str(self._loop_rule.get("triggerMode", "hold") or "hold").lower() != "holdloop":
            return
        hold_type, hold_name = self._rule_hold_target(self._loop_rule)
        if (event_type, normalized) == (hold_type, hold_name):
            self._stop_loop_rule("hold_released")

    def _start_loop_rule(self, rule: Dict[str, Any], rule_id: str, event_type: str, normalized: str) -> None:
        """Arm a repeating macro rule without blocking the event loop between runs."""
        if self._loop_rule_id == rule_id and self._loop_rule:
            return
        if self._loop_rule_id and self._loop_rule_id != rule_id:
            self._stop_loop_rule("replaced")
        self._loop_rule = rule
        self._loop_rule_id = rule_id
        self._loop_rule_key = f"{rule_id}:loop:{event_type}:{normalized}"
        self._loop_stop_requested = False
        interval_ms = max(1, int(rule.get("loopIntervalMs", rule.get("cooldownMs", 1)) or 1))
        self._loop_timer.setInterval(interval_ms)
        self._loop_timer.start()
        log_message(f"MouseMacro loop start: {self._loop_rule_key} intervalMs={interval_ms}")
        self._notify_active_state_changed()

    def _stop_loop_rule(self, reason: str) -> None:
        """Stop the active repeating macro rule and request cancellation if mid-run."""
        if not self._loop_rule and not self._loop_timer.isActive():
            return
        log_message(f"MouseMacro loop stop: id={self._loop_rule_id} reason={reason}")
        self._loop_timer.stop()
        self._loop_stop_requested = True
        if self._executing and self._current_rule is self._loop_rule:
            self._cancel_requested = True
        self._loop_rule = None
        self._loop_rule_id = ""
        self._loop_rule_key = ""

    def _run_loop_tick(self) -> None:
        """Execute one loop iteration when the active loop rule is still armed."""
        if not self._loop_rule:
            self._loop_timer.stop()
            return
        if self._executing:
            return
        rule = self._loop_rule
        rule_id = self._loop_rule_id
        trigger_mode = str(rule.get("triggerMode", "hold") or "hold").lower()
        if trigger_mode == "holdloop" and not self._rule_hold_is_pressed(rule, rule_id, ""):
            self._stop_loop_rule("hold_not_pressed")
            return
        if trigger_mode == "toggleloop" and rule_id not in self._toggled_rule_ids:
            self._stop_loop_rule("toggle_not_armed")
            return
        if bool(rule.get("loopWhilePressHeld", False)) and not self._rule_press_is_pressed(rule):
            return
        actions = rule.get("actions", [])
        log_message(f"MouseMacro loop firing rule: {self._loop_rule_key} actions={len(actions) if isinstance(actions, list) else 'invalid'}")
        self._execute_actions(actions, rule=rule, rule_key=self._loop_rule_key)
        if self._loop_stop_requested:
            self._stop_loop_rule("cancelled")

    def _fire_matching_rules(self, event_type: str, pressed_name: str) -> None:
        config = self._get_config()
        for index, rule in enumerate(self._load_rules(config)):
            if not isinstance(rule, dict) or not rule.get("enabled", False):
                continue
            if str(rule.get("triggerMode", "hold") or "hold").lower() in {"holdloop", "toggleloop"}:
                continue
            press_type, press_name = self._rule_press_target(rule)
            if press_type != event_type or press_name != pressed_name:
                continue
            rule_id = str(rule.get("id") or index)
            if not self._rule_hold_is_pressed(rule, rule_id, event_type):
                log_message(
                    f"MouseMacro rule press matched but hold missing: id={rule_id} "
                    f"press={event_type}:{pressed_name}"
                )
                continue
            if not self._rule_is_armed(rule, rule_id):
                log_message(f"MouseMacro rule ignored until armed: id={rule_id} press={event_type}:{pressed_name}")
                continue
            rule_key = f"{rule_id}:{event_type}:{pressed_name}"
            rule_id = str(rule.get("id") or index)
            cooldown_ms = max(0, int(rule.get("cooldownMs", 0) or 0))
            if cooldown_ms > 0:
                last_fire = self._last_rule_fire_at.get(rule_id, 0.0)
                elapsed_ms = (time.monotonic() - last_fire) * 1000.0
                if elapsed_ms < cooldown_ms:
                    log_message(f"MouseMacro rule cooldown active: id={rule_id} elapsedMs={elapsed_ms:.0f} cooldownMs={cooldown_ms}")
                    continue
            if rule_key in self._active_rule_keys:
                log_message(f"MouseMacro rule suppressed until release: {rule_key}")
                continue
            self._active_rule_keys.add(rule_key)
            self._last_rule_fire_at[rule_id] = time.monotonic()
            actions = rule.get("actions", [])
            log_message(f"MouseMacro firing rule: {rule_key} actions={len(actions) if isinstance(actions, list) else 'invalid'}")
            self._execute_actions(actions, rule=rule, rule_key=rule_key)

    def _iter_rule_inputs(self) -> tuple[Set[str], Set[str]]:
        """Return mouse/key names that polling should watch for active rules."""
        mouse_names: Set[str] = set()
        key_names: Set[str] = set()
        for rule in self._load_rules(self._get_config()):
            if not isinstance(rule, dict) or not rule.get("enabled", False):
                continue
            for field in ("holdMouseButton", "pressMouseButton", "toggleOnMouseButton", "toggleOffMouseButton"):
                value = self._normalize_input_name("mouse", str(rule.get(field, "")))
                if value:
                    mouse_names.add(value)
            for field in ("holdKey", "pressKey", "toggleOnKey", "toggleOffKey"):
                value = self._normalize_input_name("key", str(rule.get(field, "")))
                if value:
                    key_names.add(value)
        return mouse_names, key_names

    def _poll_input_state(self) -> None:
        """Poll input state so macros still work when hooks are unavailable/missed."""
        if not self._get_config().get("enabled", False):
            self.sync_runtime()
            return
        mouse_names, key_names = self._iter_rule_inputs()
        for button in mouse_names:
            is_pressed = self._mouse_button_pressed(button)
            if is_pressed != (button in self._pressed_mouse_buttons):
                self._on_global_input_event("mouse", button, is_pressed)
        for key in key_names:
            is_pressed = self._key_pressed(key)
            if is_pressed != (key in self._pressed_keys):
                self._on_global_input_event("key", key, is_pressed)

    def _mouse_button_pressed(self, button_name: str) -> bool:
        """Return whether a mouse button is currently pressed."""
        vk = MOUSE_BUTTON_VKS.get(self._normalize_input_name("mouse", button_name))
        return bool(vk and user32.GetAsyncKeyState(vk) & 0x8000)

    def _key_pressed(self, key_name: str) -> bool:
        """Return whether a key is currently pressed."""
        key = self._normalize_input_name("key", key_name)
        modifier_vks = {"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "meta": 0x5B}
        vk = modifier_vks.get(key) or key_to_vk(key)
        return bool(vk and user32.GetAsyncKeyState(vk) & 0x8000)

    def _panic_hotkey_matches(self, normalized_key: str) -> bool:
        """Return whether a key press matches the configured macro panic hotkey."""
        if not normalized_key:
            return False
        cfg = self._get_config()
        hotkey = cfg.get("panicHotkey", {}) if isinstance(cfg, dict) else {}
        if not isinstance(hotkey, dict):
            hotkey = {}
        key = self._normalize_input_name("key", str(hotkey.get("key", "F12") or "F12"))
        if not key or normalized_key != key:
            return False
        expected = {
            "modCtrl": 0x11,
            "modAlt": 0x12,
            "modShift": 0x10,
            "modWin": 0x5B,
        }
        for field, vk in expected.items():
            if bool(hotkey.get(field, False)) != bool(user32.GetAsyncKeyState(vk) & 0x8000):
                return False
        return True

    def _request_panic_stop(self, reason: str) -> None:
        """Force-stop any running/toggled macro path and release held outputs."""
        log_message(f"MouseMacro panic stop requested: reason={reason}")
        self._force_cancel_requested = True
        self._cancel_requested = True
        self._loop_stop_requested = True
        self._loop_timer.stop()
        self._loop_rule = None
        self._loop_rule_id = ""
        self._loop_rule_key = ""
        self._notify_active_state_changed()
        self._toggled_rule_ids.clear()
        self._active_rule_keys.clear()
        self._release_held_outputs()
        self._notify_active_state_changed()

    def _execute_actions(
        self,
        actions: Any,
        *,
        rule: Dict[str, Any] | None = None,
        rule_key: str = "",
    ) -> None:
        """Execute a bounded sequence of macro actions."""
        if not isinstance(actions, list):
            return
        self._executing = True
        self._notify_active_state_changed()
        self._cancel_requested = False
        self._force_cancel_requested = False
        self._held_output_keys.clear()
        self._held_output_mouse_buttons.clear()
        self._current_rule = rule or {}
        self._current_rule_key = rule_key
        cancelled = False
        try:
            scheduler = ActionScheduler(
                self._execute_logged_action,
                should_cancel=self._should_cancel_actions,
                sleep=time.sleep,
            )
            scheduler.run(actions)
            cancelled = self._should_cancel_actions()
        finally:
            cancelled = cancelled or self._should_cancel_actions()
            if cancelled:
                self._execute_cancel_actions(self._current_rule.get("onCancel", []) if self._current_rule else [])
            self._release_held_outputs()
            self._executing = False
            self._cancel_requested = False
            self._force_cancel_requested = False
            self._current_rule = None
            self._current_rule_key = ""
            self._notify_active_state_changed()

    def _should_cancel_actions(self) -> bool:
        return bool(self._force_cancel_requested or (self._current_rule and self._current_rule.get("interruptible") and self._cancel_requested))

    def _execute_logged_action(self, action: Dict[str, Any]) -> None:
        log_message(f"MouseMacro action: {action}")
        self._execute_action(action)

    def _execute_action(self, action: Dict[str, Any]) -> None:
        action_type = str(action.get("type", "") or "")
        if action_type == "mouseClick":
            self._action_executor.click_mouse(
                str(action.get("button", "left") or "left"),
                hold_ms=self._bounded_int(action.get("holdMs", 0), 0, 0, 5000),
            )
        elif action_type == "mouseDown":
            self._send_mouse_down(str(action.get("button", "left") or "left"))
        elif action_type == "mouseUp":
            self._send_mouse_up(str(action.get("button", "left") or "left"))
        elif action_type == "mouseMove":
            self._action_executor.mouse_move(
                self._bounded_int(action.get("x", 0), 0, -100000, 100000),
                self._bounded_int(action.get("y", 0), 0, -100000, 100000),
            )
        elif action_type == "mouseMoveRelative":
            self._action_executor.mouse_move_relative(
                self._bounded_int(action.get("dx", 0), 0, -32767, 32767),
                self._bounded_int(action.get("dy", 0), 0, -32767, 32767),
            )
        elif action_type == "mouseScroll":
            self._action_executor.mouse_scroll(
                dx=self._bounded_int(action.get("dx", 0), 0, -12000, 12000),
                dy=self._bounded_int(action.get("dy", action.get("amount", 0)), 0, -12000, 12000),
            )
        elif action_type == "key":
            self._send_key(str(action.get("key", "") or ""))
        elif action_type == "keyDown":
            self._send_key_down(str(action.get("key", "") or ""))
        elif action_type == "keyUp":
            self._send_key_up(str(action.get("key", "") or ""))
        elif action_type == "hotkey":
            self._action_executor.press_hotkey(action)
        elif action_type == "text":
            self._action_executor.type_text(str(action.get("text", "") or ""))

    def _bounded_int(self, value: Any, default: int = 0, minimum: int = 0, maximum: int = 60000) -> int:
        try:
            parsed = int(value)
        except Exception:
            parsed = default
        return max(minimum, min(maximum, parsed))

    def _send_key(self, key: str) -> None:
        vk = key_to_vk(key)
        if not vk:
            return
        self._input_service.press_key(key)

    def _send_mouse_down(self, button: str) -> None:
        button_name = self._normalize_input_name("mouse", button) or "left"
        self._action_executor.mouse_down(button_name)
        if button_name not in self._held_output_mouse_buttons:
            self._held_output_mouse_buttons.append(button_name)

    def _send_mouse_up(self, button: str) -> None:
        button_name = self._normalize_input_name("mouse", button) or "left"
        self._action_executor.mouse_up(button_name)
        self._held_output_mouse_buttons = [
            held for held in self._held_output_mouse_buttons if held != button_name
        ]

    def _send_key_down(self, key: str) -> None:
        vk = key_to_vk(key)
        if not vk:
            return
        key_name = str(key or "")
        self._input_service.key_down(key_name)
        normalized = key_name.strip().lower()
        if normalized and normalized not in self._held_output_keys:
            self._held_output_keys.append(normalized)

    def _send_key_up(self, key: str) -> None:
        vk = key_to_vk(key)
        if not vk:
            return
        key_name = str(key or "")
        self._input_service.key_up(key_name)
        normalized = key_name.strip().lower()
        self._held_output_keys = [held for held in self._held_output_keys if held != normalized]

    def _execute_cancel_actions(self, actions: Any) -> None:
        """Run bounded cleanup actions without delays when a macro is cancelled."""
        if not isinstance(actions, list):
            return
        for action in actions[:16]:
            if not isinstance(action, dict):
                continue
            action_type = str(action.get("type", "") or "")
            if action_type in {"keyUp", "mouseClick", "mouseDown", "mouseUp", "mouseMove", "mouseMoveRelative", "mouseScroll", "key", "hotkey", "text"}:
                log_message(f"MouseMacro cancel action: {action}")
                self._execute_action(action)

    def _release_held_outputs(self) -> None:
        """Best-effort cleanup for any down event emitted by this macro run."""
        while self._held_output_mouse_buttons:
            button = self._held_output_mouse_buttons.pop()
            log_message(f"MouseMacro releasing held output mouse button: {button}")
            self._input_service.mouse_up(button)
        while self._held_output_keys:
            key = self._held_output_keys.pop()
            log_message(f"MouseMacro releasing held output key: {key}")
            self._input_service.key_up(key)

    def _send_hotkey(self, action: Dict[str, Any]) -> None:
        self._input_service.press_hotkey(action)

    def _send_text(self, text: str) -> None:
        self._input_service.type_text(text)
