"""Unit tests for Playwright-based Browser Automation adapter."""
import pytest
from unittest.mock import AsyncMock, MagicMock

from core.agent_actions import AgentAction, ActionType
from core.browser_agent import BrowserAgent, perform_on_page


@pytest.mark.asyncio
async def test_browser_agent_aria_target_order():
    mock_page = MagicMock()
    mock_button_loc = AsyncMock()
    mock_button_loc.count.return_value = 1
    mock_page.get_by_role.return_value = mock_button_loc

    agent = BrowserAgent(mock_page)
    loc = await agent.get_target_locator("button:Submit")

    mock_page.get_by_role.assert_called_with("button", name="Submit")
    assert loc == mock_button_loc.first


@pytest.mark.asyncio
async def test_browser_agent_fill_password_field_raises_permission_error():
    mock_page = MagicMock()
    mock_loc = AsyncMock()
    mock_loc.count.return_value = 1
    mock_loc.is_visible.return_value = True
    mock_loc.is_enabled.return_value = True
    mock_loc.get_attribute.return_value = "password"  # Password field!

    mock_page.locator.return_value = mock_loc
    agent = BrowserAgent(mock_page)

    with pytest.raises(PermissionError, match="Protected"):
        action = AgentAction(type=ActionType.BROWSER_TYPE, target="#pwd", arguments={"text": "secret"})
        await perform_on_page(action, mock_page)
