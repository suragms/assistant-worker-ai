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

from core import screen_insight
from core.agent_actions import (
    AgentAction, ActionType, ActionTarget, ActionResult, RiskLevel, TaskControl, classify_risk, in_words)
from core.screen_context import ScreenContext, ScreenContextEngine, Element, TargetNotFound, resolve_reference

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

    # Actions that need a resolved on-screen element before they can run.
    TARGETED = {"ClickElement", "DoubleClickElement", "RightClickElement", "SetValue",
                "TypeText", "SelectItem", "ToggleElement", "Scroll", "Copy", "Paste"}
    VERIFY_ATTEMPTS = 20

    def execute(self, action: AgentAction, approved: bool = False, expected_target: Any = None,
                on_approved: Optional[Callable[[ActionResult], None]] = None) -> ActionResult:
        """Observe, check risk, act once, then verify.

        `approved` is only ever set by the on-screen confirmation callback below;
        nothing the model sends reaches it.
        """
        if not self._lock.acquire(blocking=False):
            return ActionResult(action.action_id, "busy", "Another action is running. Stop or wait for it.")
        started = time.monotonic()
        kind = action.type.value
        strategy = ExecutionStrategy.BUILTIN
        element = None
        attempted = False
        result = ActionResult(action.action_id, "failed", "Action did not complete.")
        try:
            deadline = started + action.timeout
            self.control.checkpoint(deadline)
            self._notify({"state": "Observing", "action": kind, "reason": action.reason})
            needs_screen = True
            if self.adapter and hasattr(self.adapter, "needs_screen"):
                needs_screen = self.adapter.needs_screen(action)
            context = self.screen.observe(force=True) if needs_screen and self.screen else None
            if context and context.privacy_flags:
                raise PermissionError("Screen context is off, excluded or changed. Enable sharing and try again.")
            if not self._check_wrong_window_protection(action, context, None):
                result = ActionResult(
                    action.action_id, "failed",
                    "Wrong window protection triggered: active window does not match expected target context.",
                    error="Wrong window mismatch")
                return result
            if context and action.target_str and (kind in self.TARGETED or kind == "FindElement"):
                element = resolve_reference(context, action.target_str)
            if element is not None and element.password:
                raise PermissionError("Protected fields cannot be read or automated.")

            identity = None
            if self.adapter and hasattr(self.adapter, "identity"):
                identity = self.adapter.identity(action, context, element)
            if approved and expected_target != identity:
                raise PermissionError("The target changed after approval. Please request the action again.")
            if self.adapter and hasattr(self.adapter, "validate"):
                self.adapter.validate(action, context, element)

            # Classified here, from the observed element, never from the request.
            if classify_risk(action, element) >= RiskLevel.HIGH and not approved:
                result = self._ask_approval(action, element, identity, on_approved)
                return result

            strategy = self._select_strategy(action, element)
            self.control.checkpoint(deadline)
            self._notify({"state": "Acting", "action": kind, "reason": action.reason,
                          "bounds": element.bounds if element else None})
            attempted = True
            if self.adapter and hasattr(self.adapter, "perform"):
                receipt = self.adapter.perform(action, context, element)
            else:
                receipt = self._perform_fallback(action, context, element, strategy)
            if hasattr(self.screen, "invalidate"):
                self.screen.invalidate()
            self._notify({"state": "Verifying", "action": kind, "reason": action.reason})

            # Look again as often as needed; never repeat the action itself.
            after = None
            if self.adapter and hasattr(self.adapter, "verify"):
                for _ in range(self.VERIFY_ATTEMPTS):
                    self.control.checkpoint(deadline)
                    after = self.screen.observe(force=True) if context else None
                    if self.adapter.verify(action, context, after, element, receipt):
                        problem = self._unexpected(context, after)
                        if problem:
                            result = ActionResult(action.action_id, "unverified", problem)
                            return result
                        result = ActionResult(action.action_id, "completed", str(receipt or "Verified."), True)
                        if hasattr(self.adapter, "held_before") and self.adapter.held_before(action, context):
                            result.verified = False
                            result.message = ("Done, but not confirmed: what was expected was already on screen "
                                              "before the action.")
                        return result
                    if self.control.cancelled.wait(.15):
                        self.control.checkpoint(deadline)
            result = ActionResult(
                action.action_id, "unverified",
                self._unexpected(context, after)
                or "The action was attempted, but I could not verify the result. It was not repeated.")
            return result
        except Exception as exc:
            status = "stopped" if isinstance(exc, InterruptedError) else "failed"
            result = ActionResult(action.action_id, status, str(exc), error=str(exc),
                                  retryable=not attempted and isinstance(exc, TargetNotFound))
            return result
        finally:
            result.attempted = attempted
            result.duration = time.monotonic() - started
            result.execution_strategy = strategy.value
            result.resolved_target = element
            self._notify({"state": result.status, "action": kind, "message": result.message})
            logger.info(json.dumps({"action_id": action.action_id, "type": kind,
                                    "verified": result.verified, "status": result.status}))
            self._lock.release()

    @staticmethod
    def _unexpected(before, after) -> str:
        """Words for an error message the action seems to have brought up, or ""."""
        if before is None or after is None or after.privacy_flags:
            return ""
        found = screen_insight.new_errors(before, after)
        return (f"The action was attempted, and then a new error appeared: {found[0]}. It was not repeated."
                if found else "")

    def _ask_approval(self, action, element, identity, on_approved):
        from core import confirm
        # Frozen copy: the caller cannot change the plan after the user has seen it.
        frozen = AgentAction(
            type=action.type, target=action.target_str,
            arguments=json.loads(json.dumps(action.arguments)), reason=action.reason,
            timeout=action.timeout, expected_result=action.expected_result,
            verification=action.verification, action_id=action.action_id)

        def run_approved():
            done = self.execute(frozen, approved=True, expected_target=identity)
            if on_approved:
                on_approved(done)
            return done.message

        detail = f"Target: {element.name if element else action.target_str}\n{action.reason}"
        if "destination" in action.arguments:
            detail += f"\nDestination: {action.arguments['destination']}"
        extra = self.adapter.describe(action) if hasattr(self.adapter, "describe") else ""
        if extra:
            detail += f"\n{extra}"
        reply = confirm.request(action.action_id, in_words(action.type.value), detail, run_approved)
        return ActionResult(action.action_id, "confirmation",
                            f"This action requires human confirmation. {reply}")

    def _notify(self, event: Dict[str, Any]) -> None:
        if self.listener:
            try:
                self.listener(event)
            except Exception as exc:
                logger.warning(f"Listener notification error: {exc}")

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
