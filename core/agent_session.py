"""Multi-step Agent Session state machine, task controller, and ownership management."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
import uuid

from core.agent_actions import AgentAction, ActionType, ActionResult, RiskLevel, TaskControl
from core.action_executor import ActionExecutor
from core.action_verifier import ActionVerifier, VerificationResult
from core.screen_context import ScreenContextEngine, ScreenContext, Element

logger = logging.getLogger("assistant.session")


class SessionStatus(str, Enum):
    IDLE = "IDLE"
    PLANNING = "PLANNING"
    OBSERVING = "OBSERVING"
    RESOLVING = "RESOLVING"
    ACTING = "ACTING"
    VERIFYING = "VERIFYING"
    WAITING_USER = "WAITING_USER"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TAKEN_OVER = "TAKEN_OVER"


@dataclass
class TaskStep:
    """Individual step in a multi-step task execution plan."""
    step_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    description: str = ""
    action: Optional[AgentAction] = None
    status: str = "pending"  # pending, running, completed, failed, cancelled, retrying
    execution_result: Optional[ActionResult] = None
    verification_result: Optional[VerificationResult] = None
    attempt_count: int = 0
    created_at: float = field(default_factory=time.time)
    finished_at: Optional[float] = None


class CancellationToken:
    """Thread-safe cancellation and pause latch."""

    def __init__(self):
        self._cancelled = threading.Event()
        self._resumed = threading.Event()
        self._resumed.set()

    def cancel(self):
        self._cancelled.set()
        self._resumed.set()

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def pause(self):
        self._resumed.clear()

    def resume(self):
        self._resumed.set()

    def is_paused(self) -> bool:
        return not self._resumed.is_set()

    def throw_if_cancelled(self):
        if self._cancelled.is_set():
            raise InterruptedError("Task cancelled by user request.")

    def checkpoint(self, timeout: float = 30.0):
        start = time.monotonic()
        while not self._resumed.wait(0.05):
            if self._cancelled.is_set():
                raise InterruptedError("Task cancelled while paused.")
            if time.monotonic() - start >= timeout:
                raise TimeoutError("Pause timeout exceeded.")
        if self._cancelled.is_set():
            raise InterruptedError("Task cancelled.")


class AutomationOwnership:
    """Global atomic lock ensuring single-agent mouse/keyboard ownership."""

    _lock = threading.Lock()
    _current_owner: Optional[str] = None
    _acquired_at: float = 0.0

    @classmethod
    def acquire(cls, session_id: str, timeout: float = 10.0) -> bool:
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            with cls._lock:
                if cls._current_owner is None or cls._current_owner == session_id:
                    cls._current_owner = session_id
                    cls._acquired_at = time.monotonic()
                    return True
                # Auto-expire stale locks older than 60 seconds
                if time.monotonic() - cls._acquired_at > 60.0:
                    logger.warning(f"Stealing stale ownership lock from session {cls._current_owner}")
                    cls._current_owner = session_id
                    cls._acquired_at = time.monotonic()
                    return True
            time.sleep(0.05)
        return False

    @classmethod
    def release(cls, session_id: str):
        with cls._lock:
            if cls._current_owner == session_id:
                cls._current_owner = None
                cls._acquired_at = 0.0

    @classmethod
    def is_owner(cls, session_id: str) -> bool:
        with cls._lock:
            return cls._current_owner == session_id


class AgentSession:
    """Multi-step agent session orchestrator managing execution, verification, and human takeover."""

    def __init__(
        self,
        session_id: Optional[str] = None,
        screen: Optional[ScreenContextEngine] = None,
        executor: Optional[ActionExecutor] = None,
        verifier: Optional[ActionVerifier] = None,
    ):
        self.session_id = session_id or uuid.uuid4().hex
        self.status = SessionStatus.IDLE
        self.history: deque[TaskStep] = deque(maxlen=200)
        self.cancellation_token = CancellationToken()

        self.screen = screen
        self.executor = executor
        self.verifier = verifier or ActionVerifier()
        self.status_listener: Optional[Callable[[SessionStatus, str], None]] = None

    def set_status(self, status: SessionStatus, message: str = ""):
        self.status = status
        logger.info(f"Session {self.session_id} status -> {status.value}: {message}")
        if self.status_listener:
            try:
                self.status_listener(status, message)
            except Exception as e:
                logger.warning(f"Status listener error: {e}")

    def execute_plan(self, steps: List[TaskStep]) -> List[TaskStep]:
        """Executes a multi-step task plan cleanly in order."""
        if not AutomationOwnership.acquire(self.session_id, timeout=5.0):
            self.set_status(SessionStatus.FAILED, "Could not acquire desktop automation ownership.")
            return []

        try:
            self.set_status(SessionStatus.ACTING, "Starting plan execution.")
            for step in steps:
                self.cancellation_token.checkpoint()
                if self.status in (SessionStatus.CANCELLED, SessionStatus.TAKEN_OVER, SessionStatus.FAILED):
                    break

                success = self.execute_step(step)
                self.history.append(step)

                if not success:
                    self.set_status(SessionStatus.FAILED, f"Step '{step.description}' failed.")
                    break

            if self.status not in (SessionStatus.CANCELLED, SessionStatus.TAKEN_OVER, SessionStatus.FAILED):
                self.set_status(SessionStatus.COMPLETED, "All task steps completed.")
        except InterruptedError as exc:
            self.set_status(SessionStatus.CANCELLED, f"Execution stopped: {exc}")
        except Exception as exc:
            logger.exception("Task plan execution exception")
            self.set_status(SessionStatus.FAILED, f"Error: {exc}")
        finally:
            AutomationOwnership.release(self.session_id)

        return list(self.history)

    def execute_step(self, step: TaskStep) -> bool:
        """Executes a single step: OBSERVE -> ACT -> OBSERVE -> VERIFY -> RETRY IF SAFE."""
        if not step.action:
            step.status = "completed"
            return True

        step.status = "running"
        action = step.action

        while step.attempt_count <= self.verifier.MAX_RETRIES:
            step.attempt_count += 1
            self.cancellation_token.checkpoint()

            # 1. OBSERVE BEFORE
            self.set_status(SessionStatus.OBSERVING, f"Observing before step: {step.description}")
            before_context = self.screen.observe() if self.screen else None

            # 2. ACT
            self.set_status(SessionStatus.ACTING, f"Executing action: {action.type.value}")
            exec_result = self.executor.execute(action) if self.executor else ActionResult(
                action_id=action.action_id, status="SUCCESS", message="Dry run", verified=True
            )
            step.execution_result = exec_result

            # 3. OBSERVE AFTER
            self.set_status(SessionStatus.OBSERVING, "Observing after action execution")
            after_context = self.screen.observe(force=True) if self.screen else None

            # 4. VERIFY
            self.set_status(SessionStatus.VERIFYING, "Verifying action postconditions")
            ver_result = self.verifier.verify_action(action, before_context, after_context, exec_result)
            step.verification_result = ver_result

            if ver_result.success or exec_result.verified:
                step.status = "completed"
                step.finished_at = time.time()
                return True

            # If verification failed, check if retry is safe
            if not self.verifier.can_retry(action, step.attempt_count):
                logger.warning(f"Step '{step.description}' failed verification and is not safe for auto-retry.")
                step.status = "failed"
                step.finished_at = time.time()
                return False

            logger.info(f"Retrying step '{step.description}' (attempt {step.attempt_count + 1})...")
            step.status = "retrying"
            time.sleep(0.5)

        step.status = "failed"
        step.finished_at = time.time()
        return False

    def stop(self):
        """Immediately cancels task without closing user applications."""
        self.cancellation_token.cancel()
        if self.executor:
            self.executor.control.stop()
        AutomationOwnership.release(self.session_id)
        self.set_status(SessionStatus.CANCELLED, "Automation stopped by user.")

    def pause(self):
        """Pauses the execution loop safely between steps."""
        self.cancellation_token.pause()
        if self.executor:
            self.executor.control.pause()
        self.set_status(SessionStatus.PAUSED, "Automation paused.")

    def resume(self):
        """Resumes a paused execution loop."""
        self.cancellation_token.resume()
        if self.executor:
            self.executor.control.resume()
        self.set_status(SessionStatus.ACTING, "Automation resumed.")

    def take_over(self):
        """User takes manual control over desktop session."""
        self.cancellation_token.cancel()
        if self.executor:
            self.executor.control.stop()
        AutomationOwnership.release(self.session_id)
        self.set_status(SessionStatus.TAKEN_OVER, "Human user took over desktop control.")

    def wait_for_window(self, title: str, timeout: float = 10.0) -> bool:
        """Bounded wait condition for a window matching title to appear."""
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            self.cancellation_token.checkpoint()
            if self.screen:
                ctx = self.screen.observe(force=True)
                if ctx and title.casefold() in ctx.active_window_title.casefold():
                    return True
            time.sleep(0.2)
        return False

    def wait_for_element(self, name: str, timeout: float = 10.0) -> bool:
        """Bounded wait condition for an element matching name to appear."""
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            self.cancellation_token.checkpoint()
            if self.screen:
                ctx = self.screen.observe(force=True)
                if ctx and any(name.casefold() in e.name.casefold() for e in ctx.visible_elements):
                    return True
            time.sleep(0.2)
        return False
