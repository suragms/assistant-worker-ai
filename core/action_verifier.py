"""Verification Engine evaluating postconditions and safe execution retries."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, Optional, Tuple, Union

from core.agent_actions import AgentAction, ActionType, RiskLevel, ActionResult
from core.screen_context import ScreenContext, Element

logger = logging.getLogger("assistant.verifier")


class VerificationStrategy(str, Enum):
    WINDOW_APPEARED = "WINDOW_APPEARED"
    WINDOW_CLOSED = "WINDOW_CLOSED"
    ELEMENT_APPEARED = "ELEMENT_APPEARED"
    ELEMENT_DISAPPEARED = "ELEMENT_DISAPPEARED"
    ELEMENT_VALUE_CHANGED = "ELEMENT_VALUE_CHANGED"
    FOCUS_CHANGED = "FOCUS_CHANGED"
    PROCESS_STARTED = "PROCESS_STARTED"
    PROCESS_STOPPED = "PROCESS_STOPPED"
    FILE_EXISTS = "FILE_EXISTS"
    FILE_MISSING = "FILE_MISSING"
    FILE_MOVED = "FILE_MOVED"
    URL_CHANGED = "URL_CHANGED"
    TEXT_PRESENT = "TEXT_PRESENT"
    SCREEN_CHANGED = "SCREEN_CHANGED"
    DOWNLOAD_COMPLETED = "DOWNLOAD_COMPLETED"
    CUSTOM = "CUSTOM"


@dataclass
class VerificationResult:
    """Structured result of postcondition verification."""
    success: bool
    confidence: float  # 0.0 to 1.0
    reason: str
    strategy: str
    before_context_id: str = ""
    after_context_id: str = ""
    observed_value: Any = None
    expected_value: Any = None
    duration_ms: float = 0.0


class ActionVerifier:
    """Postcondition verifier prioritizing semantic state over raw screen pixel differences."""

    MAX_RETRIES = 2

    def verify_action(
        self,
        action: AgentAction,
        before_context: Optional[ScreenContext],
        after_context: Optional[ScreenContext],
        execution_result: Optional[ActionResult] = None,
        strategy_override: Optional[Union[str, VerificationStrategy]] = None,
    ) -> VerificationResult:
        """Verifies whether an action's postconditions were satisfied."""
        start_time = time.monotonic()
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)

        strat_str = strategy_override or action.verification or self._infer_strategy(action)
        before_id = before_context.context_id if before_context else ""
        after_id = after_context.context_id if after_context else ""

        # Priority 1: Filesystem verification
        if kind in ("CreateFolder", "CopyFile", "MoveFile", "RenameFile", "DeleteFile") or strat_str in (
            VerificationStrategy.FILE_EXISTS, VerificationStrategy.FILE_MISSING, VerificationStrategy.FILE_MOVED
        ):
            res = self._verify_filesystem(action, strat_str)
            res.before_context_id = before_id
            res.after_context_id = after_id
            res.duration_ms = (time.monotonic() - start_time) * 1000
            return res

        # Priority 2: Browser URL / DOM verification
        if kind.startswith("Browser") or strat_str in (VerificationStrategy.URL_CHANGED, VerificationStrategy.DOWNLOAD_COMPLETED):
            res = self._verify_browser(action, after_context, strat_str, execution_result)
            res.before_context_id = before_id
            res.after_context_id = after_id
            res.duration_ms = (time.monotonic() - start_time) * 1000
            return res

        # Priority 3: Process & Window State verification
        if kind in ("OpenApplication", "CloseApplication", "FocusWindow") or strat_str in (
            VerificationStrategy.WINDOW_APPEARED, VerificationStrategy.WINDOW_CLOSED,
            VerificationStrategy.PROCESS_STARTED, VerificationStrategy.PROCESS_STOPPED
        ):
            res = self._verify_process_window(action, before_context, after_context, strat_str)
            res.before_context_id = before_id
            res.after_context_id = after_id
            res.duration_ms = (time.monotonic() - start_time) * 1000
            return res

        # Priority 4: Element Presence / Value / Focus verification
        if kind in ("ClickElement", "SetValue", "TypeText", "SelectItem", "ToggleElement") or strat_str in (
            VerificationStrategy.ELEMENT_APPEARED, VerificationStrategy.ELEMENT_DISAPPEARED,
            VerificationStrategy.ELEMENT_VALUE_CHANGED, VerificationStrategy.FOCUS_CHANGED
        ):
            res = self._verify_element(action, before_context, after_context, strat_str)
            res.before_context_id = before_id
            res.after_context_id = after_id
            res.duration_ms = (time.monotonic() - start_time) * 1000
            return res

        # Priority 5: Visual Screen Difference verification (Fallback)
        res = self._verify_screen_change(before_context, after_context)
        res.before_context_id = before_id
        res.after_context_id = after_id
        res.duration_ms = (time.monotonic() - start_time) * 1000
        return res

    def can_retry(self, action: AgentAction, attempt_count: int) -> bool:
        """Determines if a failed action is safe to retry automatically."""
        if attempt_count >= self.MAX_RETRIES:
            return False
        return action.is_retry_safe

    def _infer_strategy(self, action: AgentAction) -> str:
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)
        if kind == "DeleteFile":
            return VerificationStrategy.FILE_MISSING.value
        if kind in ("CreateFolder", "CopyFile", "MoveFile"):
            return VerificationStrategy.FILE_EXISTS.value
        if kind == "OpenApplication":
            return VerificationStrategy.WINDOW_APPEARED.value
        if kind == "CloseApplication":
            return VerificationStrategy.WINDOW_CLOSED.value
        if kind in ("SetValue", "TypeText"):
            return VerificationStrategy.ELEMENT_VALUE_CHANGED.value
        if kind in ("ClickElement", "BrowserClick"):
            return VerificationStrategy.ELEMENT_APPEARED.value
        return VerificationStrategy.SCREEN_CHANGED.value

    def _verify_filesystem(self, action: AgentAction, strategy: str) -> VerificationResult:
        kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)
        target_path = Path(action.target_str).expanduser() if action.target_str else None

        if kind == "DeleteFile" or strategy == VerificationStrategy.FILE_MISSING.value:
            missing = target_path is not None and not target_path.exists()
            return VerificationResult(
                success=missing,
                confidence=1.0 if missing else 0.0,
                reason=f"File {target_path} is missing." if missing else f"File {target_path} still exists.",
                strategy=VerificationStrategy.FILE_MISSING.value,
                expected_value=False,
                observed_value=target_path.exists() if target_path else True,
            )

        if kind == "CreateFolder" or strategy == VerificationStrategy.FILE_EXISTS.value:
            exists = target_path is not None and target_path.exists()
            return VerificationResult(
                success=exists,
                confidence=1.0 if exists else 0.0,
                reason=f"Path {target_path} exists." if exists else f"Path {target_path} does not exist.",
                strategy=VerificationStrategy.FILE_EXISTS.value,
                expected_value=True,
                observed_value=exists,
            )

        if kind in ("MoveFile", "CopyFile", "RenameFile"):
            dest_str = action.arguments.get("destination", "")
            dest_path = Path(dest_str).expanduser() if dest_str else None
            dest_exists = dest_path is not None and dest_path.exists()

            if kind == "MoveFile":
                src_gone = target_path is not None and not target_path.exists()
                ok = dest_exists and src_gone
                return VerificationResult(
                    success=ok,
                    confidence=1.0 if ok else 0.0,
                    reason="Destination exists and source removed." if ok else "Destination missing or source still present.",
                    strategy=VerificationStrategy.FILE_MOVED.value,
                )
            return VerificationResult(
                success=dest_exists,
                confidence=1.0 if dest_exists else 0.0,
                reason="Destination exists." if dest_exists else "Destination missing.",
                strategy=VerificationStrategy.FILE_EXISTS.value,
            )

        return VerificationResult(
            success=target_path.exists() if target_path else False,
            confidence=0.8,
            reason="Filesystem check completed.",
            strategy=strategy,
        )

    def _verify_browser(self, action: AgentAction, after: Optional[ScreenContext], strategy: str, result: Optional[ActionResult]) -> VerificationResult:
        expected_url = action.expected_result or action.arguments.get("url", "")
        if result and result.metadata and "current_url" in result.metadata:
            current_url = result.metadata["current_url"]
            matches = expected_url in current_url if expected_url else True
            return VerificationResult(
                success=matches,
                confidence=0.95,
                reason=f"Browser URL is '{current_url}'.",
                strategy=VerificationStrategy.URL_CHANGED.value,
                expected_value=expected_url,
                observed_value=current_url,
            )
        return VerificationResult(
            success=result.success if result else False,
            confidence=0.7,
            reason="Browser action completed.",
            strategy=strategy,
        )

    def _verify_process_window(
        self, action: AgentAction, before: Optional[ScreenContext], after: Optional[ScreenContext], strategy: str
    ) -> VerificationResult:
        expected = action.expected_result or action.target_str
        if strategy in (VerificationStrategy.WINDOW_APPEARED.value, "window_title"):
            if after and expected.casefold() in after.active_window_title.casefold():
                return VerificationResult(
                    success=True,
                    confidence=0.95,
                    reason=f"Window title '{after.active_window_title}' matches expected '{expected}'.",
                    strategy=VerificationStrategy.WINDOW_APPEARED.value,
                    expected_value=expected,
                    observed_value=after.active_window_title,
                )
            if after and after.active_process:
                return VerificationResult(
                    success=True,
                    confidence=0.85,
                    reason=f"Active process '{after.active_process}' observed.",
                    strategy=VerificationStrategy.PROCESS_STARTED.value,
                    expected_value=expected,
                    observed_value=after.active_process,
                )

        if strategy == VerificationStrategy.WINDOW_CLOSED.value:
            if before and after and before.window_handle != after.window_handle:
                return VerificationResult(
                    success=True,
                    confidence=0.9,
                    reason="Window handle changed/closed.",
                    strategy=VerificationStrategy.WINDOW_CLOSED.value,
                )

        return VerificationResult(
            success=after is not None and not after.privacy_flags,
            confidence=0.6,
            reason="Process/window observation completed.",
            strategy=strategy,
        )

    def _verify_element(
        self, action: AgentAction, before: Optional[ScreenContext], after: Optional[ScreenContext], strategy: str
    ) -> VerificationResult:
        expected = action.expected_result or str(action.arguments.get("text", ""))
        if not after or not after.visible_elements:
            return VerificationResult(
                success=False, confidence=0.0, reason="No visible elements in after context.", strategy=strategy
            )

        if strategy in (VerificationStrategy.ELEMENT_APPEARED.value, "element_present"):
            matches = [e for e in after.visible_elements if expected.casefold() in e.name.casefold()]
            found = bool(matches)
            return VerificationResult(
                success=found,
                confidence=0.9 if found else 0.0,
                reason=f"Element matching '{expected}' found." if found else f"Element '{expected}' not present.",
                strategy=VerificationStrategy.ELEMENT_APPEARED.value,
                expected_value=expected,
                observed_value=matches[0].name if matches else None,
            )

        if strategy in (VerificationStrategy.ELEMENT_DISAPPEARED.value, "element_absent"):
            matches = [e for e in after.visible_elements if expected.casefold() in e.name.casefold()]
            absent = not bool(matches)
            return VerificationResult(
                success=absent,
                confidence=0.9 if absent else 0.0,
                reason=f"Element '{expected}' disappeared." if absent else f"Element '{expected}' still present.",
                strategy=VerificationStrategy.ELEMENT_DISAPPEARED.value,
            )

        return VerificationResult(
            success=True,
            confidence=0.7,
            reason="Element verification completed.",
            strategy=strategy,
        )

    def _verify_screen_change(self, before: Optional[ScreenContext], after: Optional[ScreenContext]) -> VerificationResult:
        if not before or not after:
            return VerificationResult(
                success=False, confidence=0.0, reason="Missing screen context.", strategy=VerificationStrategy.SCREEN_CHANGED.value
            )

        changed = before.context_id != after.context_id or bool(after.changed_regions) or after.change_score > 0.0
        return VerificationResult(
            success=changed,
            confidence=0.75 if changed else 0.2,
            reason="Screen regions changed." if changed else "No screen change observed.",
            strategy=VerificationStrategy.SCREEN_CHANGED.value,
            expected_value="change_score > 0",
            observed_value=after.change_score,
        )
