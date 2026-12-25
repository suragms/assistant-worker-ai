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


def fixture_page(*visible):
    """A page with a button, showing the elements named; returns the page and its locators."""
    page, made = MagicMock(), {}
    page.url = "https://example.com/form"

    def locator(selector):
        if selector not in made:
            found = made[selector] = AsyncMock()
            found.first = found
            found.count.return_value = 1
            found.is_visible.return_value = selector == "#go" or selector in visible
            found.is_enabled.return_value = True
            found.get_attribute.return_value = None
        return made[selector]
    page.locator.side_effect = locator
    return page, made


@pytest.mark.asyncio
async def test_a_browser_click_without_evidence_is_not_verified():
    page, made = fixture_page()
    result = await BrowserAgent(page).click_element("#go")
    assert result["verified"] is False and "not checked" in result["message"]
    made["#go"].click.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("verification, expected", [("element_present", "#done"),
                                                    ("url_equals", "https://example.com/form")])
async def test_a_result_that_is_already_there_is_refused_before_clicking(verification, expected):
    page, made = fixture_page("#done")
    action = AgentAction(type=ActionType.BROWSER_CLICK, target="#go", verification=verification,
                         expected_result=expected)
    with pytest.raises(ValueError, match="already"):
        await perform_on_page(action, page)
    made["#go"].click.assert_not_called()
