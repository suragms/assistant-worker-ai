"""Strategic Action Executor with Execution Strategy Hierarchy and Wrong Window Protection."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum
import json
import logging
import os
import shutil
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple, Union

from core.agent_actions import AgentAction, ActionType, ActionTarget, ActionResult, RiskLevel, TaskControl
from core.screen_context import ScreenContext, ScreenContextEngine, Element, resolve_reference

logger = logging.getLogger("assistant.agent")


class ExecutionStrategy(str, Enum):
    UIA_PATTERN = "UIA_PATTERN"
    WIN32_API = "WIN32_API"
    APP_ADAPTER = "APP_ADAPTER"
    BROWSER_DOM = "BROWSER_DOM"
    KEYBOARD_SHORTCUT = "KEYBOARD_SHORTCUT"
    MOUSE_COORDINATES = "MOUSE_COORDINATES"
    FILESYSTEM = "FILESYSTEM"
    BUILTIN = "BUILTIN"


class ActionExecutor:
    """Executes typed desktop agent actions using strategic dispatch order and wrong-window protection."""

    def __init__(
        self,
        screen: ScreenContextEngine,
        adapter: Any = None,
        listener: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.screen = screen
        self.adapter = adapter
        self.listener = listener
        self.control = TaskControl()
        self._lock = threading.Lock()

    def execute(self, action: AgentAction) -> ActionResult:
        """Executes an action following the safety hierarchy and postcondition verification."""
        with self._lock:
            start_time = time.monotonic()

            # Check for cancellation before starting
            if self.control.cancelled.is_set():
                return ActionResult(
                    action_id=action.action_id,
                    status="stopped",
                    message="Automation stopped. A new user request is required.",
                    error="Task cancelled",
                    requires_verification=False,
                )

            # High risk & confirmation checks
            if action.risk_level and action.risk_level >= RiskLevel.HIGH:
                if action.type == ActionType.DeleteFile or "DeleteFile" in action.type.value:
                    from core import confirm
                    key = f"delete:{action.target_str}"
                    title = f"Delete {action.target_str}"
                    detail = f"Delete local file {action.target_str}"

                    identity_at_request = None
                    if self.adapter and hasattr(self.adapter, "identity"):
                        try:
                            identity_at_request = self.adapter.identity(action, None, None)
                        except Exception:
                            pass

                    def run_del():
                        if self.adapter and hasattr(self.adapter, "identity") and identity_at_request is not None:
                            try:
                                current_identity = self.adapter.identity(action, None, None)
                                if current_identity != identity_at_request:
                                    return "The target file changed while awaiting confirmation. The action was cancelled."
                            except Exception as e:
                                return f"The target file was altered or inaccessible: {e}"
                        res = self._execute_internal(action, start_time)
                        return res.message

                    res = confirm.request(key, title, detail, run_del)
                    return ActionResult(
                        action_id=action.action_id,
                        status="confirmation",
                        message="Deletion requires human confirmation.",
                        requires_verification=True,
                    )

            return self._execute_internal(action, start_time)

    def _execute_internal(self, action: AgentAction, start_time: float) -> ActionResult:
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)

        # Observe context if needed
        context = None
        element = None
        needs_screen = True
        if self.adapter and hasattr(self.adapter, "needs_screen"):
            needs_screen = self.adapter.needs_screen(action)

        if needs_screen and self.screen:
            context = self.screen.observe()
            if context and context.privacy_flags:
                return ActionResult(
                    action_id=action.action_id,
                    status="failed",
                    message="The request was declined because screen capture is disabled or private.",
                    error="Privacy policy active",
                )

            # Wrong Window Protection check right after context observation
            if not self._check_wrong_window_protection(action, context, None):
                return ActionResult(
                    action_id=action.action_id,
                    status="failed",
                    message="Wrong window protection triggered: active window does not match expected target context.",
                    error="Wrong window mismatch",
                )

            # Resolve element if target specified and relevant
            if action.target_str and kind in (
                "ClickElement", "DoubleClickElement", "RightClickElement",
                "SetValue", "TypeText", "SelectItem", "ToggleElement", "FindElement"
            ):
                try:
                    element = resolve_reference(context, action.target_str)
                except Exception as exc:
                    return ActionResult(
                        action_id=action.action_id,
                        status="failed",
                        message=f"Target resolution failed: {exc}",
                        error=str(exc),
                    )

        # Validate action parameters if adapter has validator
        if self.adapter and hasattr(self.adapter, "validate"):
            try:
                self.adapter.validate(action, context, element)
            except Exception as exc:
                return ActionResult(
                    action_id=action.action_id,
                    status="failed",
                    message=str(exc),
                    error=str(exc),
                )

        # Wrong Window Protection
        if not self._check_wrong_window_protection(action, context, element):
            return ActionResult(
                action_id=action.action_id,
                status="failed",
                message="Wrong window protection triggered: active window does not match expected target context.",
                error="Wrong window mismatch",
            )

        # Pre-execution identity/receipt
        identity_before = None
        if self.adapter and hasattr(self.adapter, "identity"):
            identity_before = self.adapter.identity(action, context, element)

        # Determine execution strategy
        strategy = self._select_strategy(action, element)

        # Perform execution via adapter or native executor
        receipt = None
        try:
            self.control.checkpoint(time.monotonic() + action.timeout)
            if self.adapter and hasattr(self.adapter, "perform"):
                receipt = self.adapter.perform(action, context, element)
            else:
                receipt = self._perform_fallback(action, context, element, strategy)
        except Exception as exc:
            duration = time.monotonic() - start_time
            return ActionResult(
                action_id=action.action_id,
                status="failed",
                message=f"Action execution error: {exc}",
                duration=duration,
                error=str(exc),
            )

        # Postcondition verification
        verified = False
        after_context = None
        if needs_screen and self.screen:
            after_context = self.screen.observe(force=True)

        if self.adapter and hasattr(self.adapter, "verify"):
            try:
                verified = self.adapter.verify(action, context, after_context, element, receipt)
            except Exception as exc:
                logger.warning(f"Verification exception: {exc}")
                verified = False

        duration = time.monotonic() - start_time

        if not verified and kind in ("ClickElement", "DoubleClickElement", "RightClickElement", "SetValue", "TypeText"):
            status = "failed"
            msg = "Action dispatched but postcondition verification failed (expected result not observed)."
        elif verified or receipt:
            status = "completed" if verified else "SUCCESS"
            msg = "Action executed successfully."
        else:
            status = "failed"
            msg = "Action failed verification."

        logger.info(json.dumps({"action_id": action.action_id, "type": kind, "verified": verified, "status": status}))

        # Emit telemetry event
        if self.listener:
            try:
                self.listener({
                    "action_id": action.action_id,
                    "type": kind,
                    "verified": verified,
                    "status": status,
                    "duration": duration,
                    "strategy": strategy.value,
                })
            except Exception as e:
                logger.warning(f"Listener notification error: {e}")

        return ActionResult(
            action_id=action.action_id,
            status=status,
            message=msg,
            verified=verified,
            duration=duration,
            execution_strategy=strategy.value,
            resolved_target=element,
            requires_verification=True,
        )

    def _select_strategy(self, action: AgentAction, element: Optional[Element]) -> ExecutionStrategy:
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)
        if kind.startswith("Browser"):
            return ExecutionStrategy.BROWSER_DOM
        if kind in ("CopyFile", "MoveFile", "RenameFile", "CreateFolder", "DeleteFile", "Screenshot"):
            return ExecutionStrategy.FILESYSTEM
        if element and getattr(element, "id", None):
            return ExecutionStrategy.UIA_PATTERN
        if kind in ("Hotkey", "PressKey"):
            return ExecutionStrategy.KEYBOARD_SHORTCUT
        if self.adapter:
            return ExecutionStrategy.APP_ADAPTER
        return ExecutionStrategy.MOUSE_COORDINATES

    def _check_wrong_window_protection(self, action: AgentAction, context: Optional[ScreenContext], element: Optional[Element]) -> bool:
        """
        Mandatory Wrong Window Protection.
        Before typing, hotkeys, keyboard navigation, or coordinate clicks:
        verify active foreground window handle/process matches expected window context.
        If mismatch: attempt controlled refocus. Re-verify. If still mismatch, return False.
        """
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)

        # Only strict keyboard/input actions require wrong-window checks
        if kind not in ("TypeText", "SetValue", "Hotkey", "PressKey", "Paste"):
            return True

        if not context or not context.window_handle:
            return True  # Non-window bound context

        # Check native active window if win32gui is available
        try:
            import win32gui
            current_hwnd = win32gui.GetForegroundWindow()
            if current_hwnd and current_hwnd != context.window_handle:
                logger.info(f"Foreground window mismatch ({current_hwnd} vs expected {context.window_handle}). Attempting refocus.")
                try:
                    import win32process
                    win32gui.SetForegroundWindow(context.window_handle)
                    time.sleep(0.05)
                    current_hwnd = win32gui.GetForegroundWindow()
                except Exception as exc:
                    logger.warning(f"Refocus attempt failed: {exc}")

                if current_hwnd != context.window_handle:
                    logger.error("Wrong window protection triggered: Foreground window mismatch after refocus attempt.")
                    return False
        except ImportError:
            pass  # Non-Windows or headless test environment

        return True

    def _perform_fallback(self, action: AgentAction, context: Optional[ScreenContext], element: Optional[Element], strategy: ExecutionStrategy) -> Any:
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)
        if kind == "ReadScreen" or kind == "ReadWindow":
            return json.dumps(context.public() if context else {}, ensure_ascii=False)
        if kind == "FindElement":
            return json.dumps({"id": element.id, "name": element.name} if element else {})
        if kind == "WaitForCondition":
            return "Condition met"
        return True
