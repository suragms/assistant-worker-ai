"""Typed agent action protocol, risk classification, and action target models."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from enum import Enum, IntEnum
import json
import logging
import math
import re
import threading
import time
from typing import Any, Dict, Optional, Tuple, Union
import uuid

from core.screen_context import resolve_reference, Element


class RiskLevel(IntEnum):
    SAFE = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


def in_words(kind: str) -> str:
    """An action's name as people write it: "DeleteFile" is "Delete file"."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(kind)).split(" ")
    return " ".join(word if index == 0 or word.isupper() else word.lower() for index, word in enumerate(words))


class ActionType(str, Enum):
    # Standard snake/upper names
    OPEN_APPLICATION = "OpenApplication"
    CLOSE_APPLICATION = "CloseApplication"
    FOCUS_WINDOW = "FocusWindow"
    CLICK_ELEMENT = "ClickElement"
    DOUBLE_CLICK_ELEMENT = "DoubleClickElement"
    RIGHT_CLICK_ELEMENT = "RightClickElement"
    SET_TEXT = "SetValue"
    TYPE_TEXT = "TypeText"
    PRESS_KEY = "PressKey"
    HOTKEY = "Hotkey"
    SCROLL = "Scroll"
    SELECT_ITEM = "SelectItem"
    TOGGLE_ELEMENT = "ToggleElement"
    DRAG_DROP = "DragDrop"
    OPEN_URL = "OpenURL"
    LAUNCH_PROCESS = "LaunchProcess"
    READ_SCREEN = "ReadScreen"
    READ_WINDOW = "ReadWindow"
    READ_ELEMENT = "FindElement"
    FIND_ELEMENT = "FindElement"
    COPY_TEXT = "Copy"
    PASTE_TEXT = "Paste"
    MOVE_FILE = "MoveFile"
    COPY_FILE = "CopyFile"
    RENAME_FILE = "RenameFile"
    CREATE_FOLDER = "CreateFolder"
    DELETE_FILE = "DeleteFile"
    BROWSER_NAVIGATE = "BrowserNavigate"
    BROWSER_CLICK = "BrowserClick"
    BROWSER_TYPE = "BrowserType"
    BROWSER_DOWNLOAD = "BrowserDownload"
    WAIT_FOR_CONDITION = "WaitForCondition"
    TAKE_SCREENSHOT = "Screenshot"
    SCREENSHOT = "Screenshot"
    RUN_COMMAND = "RunCommand"
    CLICK_POINT = "ClickPoint"
    LAUNCH_TERMINAL = "LaunchTerminal"

    # PascalCase aliases for backward compatibility with existing tests
    OpenApplication = "OpenApplication"
    CloseApplication = "CloseApplication"
    FocusWindow = "FocusWindow"
    ClickElement = "ClickElement"
    DoubleClickElement = "DoubleClickElement"
    RightClickElement = "RightClickElement"
    SetValue = "SetValue"
    TypeText = "TypeText"
    PressKey = "PressKey"
    Hotkey = "Hotkey"
    Scroll = "Scroll"
    SelectItem = "SelectItem"
    DragDrop = "DragDrop"
    OpenURL = "OpenURL"
    ReadScreen = "ReadScreen"
    ReadWindow = "ReadWindow"
    FindElement = "FindElement"
    Copy = "Copy"
    Paste = "Paste"
    MoveFile = "MoveFile"
    CopyFile = "CopyFile"
    RenameFile = "RenameFile"
    CreateFolder = "CreateFolder"
    DeleteFile = "DeleteFile"
    BrowserNavigate = "BrowserNavigate"
    BrowserClick = "BrowserClick"
    BrowserType = "BrowserType"
    WaitForCondition = "WaitForCondition"
    Screenshot = "Screenshot"
    RunCommand = "RunCommand"


@dataclass
class ActionTarget:
    """Structured representation of an action target."""
    semantic_name: str = ""
    automation_id: str = ""
    control_type: str = ""
    window_title: str = ""
    process_name: str = ""
    bounds: Optional[Tuple[int, int, int, int]] = None
    file_path: str = ""
    url: str = ""
    ordinal: str = ""
    raw_reference: str = ""
    resolved_element_id: str = ""

    def __post_init__(self):
        if not self.raw_reference:
            self.raw_reference = self.semantic_name or self.file_path or self.url or self.automation_id

    @classmethod
    def from_str_or_target(cls, target: Union[str, ActionTarget, dict, None]) -> ActionTarget:
        if isinstance(target, ActionTarget):
            return target
        if isinstance(target, dict):
            return cls(**target)
        if isinstance(target, str):
            return cls(semantic_name=target, raw_reference=target)
        return cls()

    def to_str(self) -> str:
        return self.raw_reference or self.semantic_name or self.file_path or self.url


@dataclass
class AgentAction:
    """Strict typed action model for the desktop agent execution loop."""
    type: ActionType
    target: Union[str, ActionTarget] = ""
    arguments: Dict[str, Any] = field(default_factory=dict)
    reason: str = "User request"
    timeout: float = 8.0
    expected_result: str = ""
    verification: str = ""
    action_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    metadata: Dict[str, Any] = field(default_factory=dict)
    risk_level: Optional[RiskLevel] = None

    def __post_init__(self):
        if not isinstance(self.type, ActionType):
            try:
                object.__setattr__(self, "type", ActionType(self.type))
            except ValueError:
                object.__setattr__(self, "type", ActionType(str(self.type)))

        if isinstance(self.target, dict):
            object.__setattr__(self, "target", ActionTarget.from_str_or_target(self.target))

        target_str = self.target.to_str() if isinstance(self.target, ActionTarget) else str(self.target)
        if len(target_str) > 2048:
            raise ValueError("Invalid target.")

        if not isinstance(self.arguments, dict):
            raise ValueError("Action arguments must be an object.")

        if not isinstance(self.timeout, (int, float)) or not math.isfinite(self.timeout) or not 0 < self.timeout <= 30:
            raise ValueError("Action timeout must be between 0 and 30 seconds.")

        valid_verifications = (
            "", "observed", "element_present", "element_absent", "window_title",
            "window_closed", "file_exists", "file_absent", "value_equals",
            "selected", "url_equals", "WINDOW_APPEARED", "WINDOW_CLOSED",
            "ELEMENT_APPEARED", "ELEMENT_DISAPPEARED", "ELEMENT_VALUE_CHANGED",
            "FILE_EXISTS", "FILE_MISSING", "FILE_MOVED", "URL_CHANGED", "SCREEN_CHANGED"
        )
        if self.verification not in valid_verifications:
            raise ValueError("Unknown verification strategy.")

        if len(json.dumps(self.arguments)) > 16000:
            raise ValueError("Action arguments are too large.")

        if self.risk_level is None:
            object.__setattr__(self, "risk_level", classify_risk(self))

    @property
    def target_str(self) -> str:
        if isinstance(self.target, ActionTarget):
            return self.target.to_str()
        return str(self.target)

    @property
    def is_retry_safe(self) -> bool:
        """Determines if the action is safe and idempotent to retry automatically."""
        kind = self.type.value if isinstance(self.type, ActionType) else str(self.type)
        if kind in ("ClickPoint", "DeleteFile", "RunCommand", "Paste", "DragDrop"):
            return False
        if self.risk_level and self.risk_level >= RiskLevel.HIGH:
            return False
        if kind in ("ReadScreen", "ReadWindow", "FindElement", "FocusWindow", "Scroll", "OpenApplication", "BrowserNavigate", "WaitForCondition"):
            return True
        return True

    @classmethod
    def from_dict(cls, value: dict) -> AgentAction:
        if not isinstance(value, dict):
            raise ValueError("Plan must contain a single action object.")
        val = dict(value)
        val.pop("risk", None)
        # Risk and metadata are decided by the app, never by the request. What
        # to_dict() writes is accepted only if it says what the app would say.
        given = val.pop("risk_level", None)
        if val.get("metadata", 0) == {}:
            del val["metadata"]
        allowed = set(cls.__dataclass_fields__) - {"risk_level", "metadata"}
        if set(val) - allowed:
            raise ValueError("Unknown action fields; model-supplied approvals are not accepted.")
        action = cls(**val)
        if given is not None and given != action.risk_level:
            raise ValueError("A request cannot set its own risk level.")
        return action

    def to_dict(self) -> dict:
        result = asdict(self)
        result["type"] = self.type.value if isinstance(self.type, ActionType) else str(self.type)
        result["target"] = self.target.to_str() if isinstance(self.target, ActionTarget) else str(self.target)
        result["risk"] = classify_risk(self).name
        return result


# Backward compatibility alias
Action = AgentAction


def classify_risk(action: AgentAction, element: Optional[Element] = None) -> RiskLevel:
    kind = action.type.value if isinstance(action.type, ActionType) else str(action.type)
    if kind in ("RunCommand", "LAUNCH_TERMINAL"):
        return RiskLevel.CRITICAL
    if kind in ("ClickPoint", "DeleteFile", "CloseApplication", "BrowserType", "Paste", "Hotkey", "PressKey", "DragDrop"):
        return RiskLevel.HIGH
    if element and getattr(element, "password", False):
        return RiskLevel.CRITICAL

    target_str = action.target_str
    text = " ".join((target_str, element.name if element else "", str(action.arguments.get("text", ""))))
    if re.search(r"\b(delete|remove|erase|format|purchase|buy|pay|send|submit|publish|uninstall|shutdown|restart|sign out|password|secret|transfer|confirm|allow)\b", text, re.I):
        return RiskLevel.HIGH

    if kind in ("ClickElement", "BrowserClick", "DoubleClickElement", "RightClickElement"):
        return RiskLevel.LOW if element and element.name and re.fullmatch(
            r"(back|next|continue|cancel|home|downloads|documents|settings|search|open|close|help)",
            element.name.strip(), re.I) else RiskLevel.HIGH

    if kind in ("MoveFile", "RenameFile", "CopyFile"):
        return RiskLevel.MEDIUM
    if kind in ("ReadScreen", "ReadWindow", "FindElement", "WaitForCondition", "Screenshot"):
        return RiskLevel.SAFE
    return RiskLevel.LOW


class TaskControl:
    """Execution cancellation and pause control latch."""
    def __init__(self):
        self.cancelled = threading.Event()
        self.resumed = threading.Event()
        self.resumed.set()

    def stop(self):
        self.cancelled.set()
        self.resumed.set()

    def pause(self):
        self.resumed.clear()

    def resume(self):
        self.resumed.set()

    def checkpoint(self, deadline: float):
        while not self.resumed.wait(.05):
            if self.cancelled.is_set() or time.monotonic() >= deadline:
                raise InterruptedError("Task stopped or timed out while paused.")
        if self.cancelled.is_set():
            raise InterruptedError("Stopped. No further actions will run.")
        if time.monotonic() >= deadline:
            raise TimeoutError("The action timed out.")


@dataclass
class ActionResult:
    action_id: str
    status: str
    message: str
    verified: bool = False
    duration: float = 0.0
    execution_strategy: str = "UIA"
    resolved_target: Any = None
    error: str = ""
    requires_verification: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.status in ("completed", "SUCCESS") or self.verified


def __getattr__(name: str):
    if name == "ActionExecutor":
        from core.action_executor import ActionExecutor
        return ActionExecutor
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
