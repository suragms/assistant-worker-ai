"""Unit tests for ActionExecutor, strategy hierarchy, and Wrong Window Protection."""
import pytest
from unittest.mock import MagicMock, patch

from core.agent_actions import AgentAction, ActionType, ActionResult, RiskLevel
from core.action_executor import ActionExecutor, ExecutionStrategy
from core.screen_context import ScreenContext, ScreenContextEngine, Element, ScreenScope


class MockScreenEngine:
    def __init__(self, hwnd=100, title="Expected Window"):
        self.hwnd = hwnd
        self.title = title
        self.scope = ScreenScope.WINDOW

    def observe(self, force=False):
        return ScreenContext(
            window_handle=self.hwnd,
            active_window_title=self.title,
            active_process="notepad.exe",
            visible_elements=[Element("btn1", "OK", "Button", (10, 10, 50, 30))]
        )


def test_action_executor_strategy_selection():
    screen = MockScreenEngine()
    executor = ActionExecutor(screen)

    # Browser DOM strategy
    b_action = AgentAction(type=ActionType.BROWSER_CLICK, target="button#submit")
    assert executor._select_strategy(b_action, None) == ExecutionStrategy.BROWSER_DOM

    # Filesystem strategy
    f_action = AgentAction(type=ActionType.CREATE_FOLDER, target="C:/temp/new_dir")
    assert executor._select_strategy(f_action, None) == ExecutionStrategy.FILESYSTEM

    # UIA Pattern strategy when element with ID is present
    elem = Element("btn1", "OK", "Button", (10, 10, 50, 30))
    c_action = AgentAction(type=ActionType.CLICK_ELEMENT, target="OK")
    assert executor._select_strategy(c_action, elem) == ExecutionStrategy.UIA_PATTERN


def test_wrong_window_protection_fails_safely_on_mismatch():
    screen = MockScreenEngine(hwnd=100, title="Target App")
    executor = ActionExecutor(screen)

    action = AgentAction(type=ActionType.TYPE_TEXT, target="SearchInput", arguments={"text": "SecretData"})
    context = screen.observe()

    # Mock win32gui to simulate foreground window mismatch (hwnd=999 instead of expected 100)
    mock_win32gui = MagicMock()
    mock_win32gui.GetForegroundWindow.return_value = 999  # Mismatching active window!
    mock_win32gui.SetForegroundWindow.return_value = None

    with patch.dict("sys.modules", {"win32gui": mock_win32gui, "win32process": MagicMock()}):
        result = executor.execute(action)
        assert result.status == "failed"
        assert "Wrong window protection" in result.message
        assert result.error == "Wrong window mismatch"


def test_delete_file_requires_confirmation():
    screen = MockScreenEngine()
    executor = ActionExecutor(screen)

    del_action = AgentAction(type=ActionType.DELETE_FILE, target="C:/temp/important.txt")
    result = executor.execute(del_action)

    assert result.status == "confirmation"
    assert "human confirmation" in result.message
