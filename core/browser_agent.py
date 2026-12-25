"""Playwright-based Browser Automation adapter with ARIA target order and download tracking."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union
from urllib.parse import urlparse

logger = logging.getLogger("assistant.browser")


class BrowserAgent:
    """Structured Playwright Browser Automation Controller."""

    def __init__(self, page: Any = None):
        self.page = page

    async def get_target_locator(self, target_str: str, page: Any = None) -> Any:
        p = page or self.page
        if not p:
            raise ValueError("No active browser page.")

        # Priority 1: ARIA Role/Name locator (e.g. role:button[name="Submit"] or button:Submit)
        if ":" in target_str and not target_str.startswith("#") and not target_str.startswith("."):
            parts = target_str.split(":", 1)
            role = parts[0].strip().lower()
            name = parts[1].strip()
            if role in ("button", "link", "textbox", "checkbox", "combobox", "heading", "tab", "menuitem"):
                try:
                    loc = p.get_by_role(role, name=name)
                    if await loc.count() > 0:
                        return loc.first
                except Exception:
                    pass

        # Priority 2: Text content locator
        try:
            loc = p.get_by_text(target_str, exact=False)
            if await loc.count() > 0:
                return loc.first
        except Exception:
            pass

        # Priority 3: Label locator
        try:
            loc = p.get_by_label(target_str)
            if await loc.count() > 0:
                return loc.first
        except Exception:
            pass

        # Priority 4: Standard CSS / XPath selector fallback
        return p.locator(target_str)

    async def navigate(self, url: str, timeout: float = 15.0) -> Dict[str, Any]:
        if urlparse(url).scheme not in ("http", "https"):
            raise ValueError("Only HTTP(S) browser navigation is supported.")
        response = await self.page.goto(url, wait_until="domcontentloaded", timeout=int(timeout * 1000))
        current = self.page.url
        ok = current.rstrip("/") == url.rstrip("/") and (response is None or response.ok)
        return {"verified": ok, "current_url": current, "message": "Navigation verified." if ok else "Redirected/failed."}

    async def click_element(self, target_str: str, timeout: float = 8.0) -> Dict[str, Any]:
        loc = await self.get_target_locator(target_str)
        if await loc.count() == 0:
            raise ValueError(f"Browser target '{target_str}' not found.")
        await loc.click(timeout=int(timeout * 1000))
        return {"verified": False, "message": f"Clicked browser target '{target_str}'. The result was not checked."}

    async def fill_field(self, target_str: str, text: str, timeout: float = 8.0) -> Dict[str, Any]:
        loc = await self.get_target_locator(target_str)
        if await loc.count() == 0:
            raise ValueError(f"Browser field '{target_str}' not found.")
        if (await loc.get_attribute("type") or "").lower() == "password":
            raise PermissionError("Protected/password fields cannot be automated.")
        await loc.fill(text, timeout=int(timeout * 1000))
        val = await loc.input_value()
        verified = val == text
        return {"verified": verified, "message": f"Field filled and verified." if verified else "Value mismatch."}

    async def handle_download(self, click_target: str, download_dir: str, timeout: float = 30.0) -> Dict[str, Any]:
        async with self.page.expect_download(timeout=int(timeout * 1000)) as download_info:
            await self.click_element(click_target, timeout=timeout)
        download = await download_info.value
        dest = Path(download_dir) / download.suggested_filename
        await download.save_as(dest)
        return {"verified": dest.exists(), "path": str(dest), "message": f"Downloaded file to {dest}."}


async def perform_on_page(action: Any, page: Any) -> Dict[str, Any]:
    kind = action.type.value if hasattr(action.type, "value") else str(action.type)
    timeout = int(action.timeout * 1000)
    agent = BrowserAgent(page)

    if kind == "BrowserNavigate":
        target = action.target_str if hasattr(action, "target_str") else str(action.target)
        if urlparse(target).scheme not in ("http", "https"):
            raise ValueError("Only HTTP(S) browser navigation is supported.")
        response = await page.goto(target, wait_until="domcontentloaded", timeout=timeout)
        verified = page.url.rstrip("/") == target.rstrip("/") and (response is None or response.ok)
        return {
            "verified": verified,
            "current_url": page.url,
            "message": "Navigation verified." if verified else "Navigation redirected or failed; inspect the page."
        }

    source_url = action.arguments.get("source_url")
    if source_url and page.url != source_url:
        raise ValueError("The browser page changed. Observe its URL before acting.")

    target_str = action.target_str if hasattr(action, "target_str") else str(action.target)
    locator = await agent.get_target_locator(target_str, page)

    if await locator.count() != 1:
        raise ValueError("The browser target is missing or ambiguous. Choose one unique element.")
    if not await locator.is_visible() or not await locator.is_enabled():
        raise ValueError("The browser target is not visible and enabled.")
    if (await locator.get_attribute("type") or "").lower() == "password":
        raise PermissionError("Protected fields cannot be automated.")

    if kind == "BrowserType":
        text = action.arguments.get("text", "")
        await locator.fill(text, timeout=timeout)
        verified = await locator.input_value(timeout=timeout) == text
    elif kind == "BrowserClick":
        if action.verification not in ("url_equals", "element_present") or not action.expected_result:
            raise ValueError("Browser clicks require a destination URL or visible selector postcondition.")
        # What is there already cannot show that the click did anything, so say so before clicking.
        if action.verification == "url_equals":
            if page.url == action.expected_result:
                raise ValueError("The page is already at that URL, so it could not show that the click worked. "
                                 "Name what the click should change.")
        else:
            there = page.locator(action.expected_result)
            if await there.count() and await there.first.is_visible():
                raise ValueError("That element is already visible, so it could not show that the click worked. "
                                 "Name something the click should bring up.")
        await locator.click(timeout=timeout)
        if action.verification == "url_equals":
            await page.wait_for_url(action.expected_result, timeout=timeout)
            verified = page.url == action.expected_result
        else:
            expected = page.locator(action.expected_result)
            await expected.wait_for(state="visible", timeout=timeout)
            verified = await expected.count() == 1 and await expected.is_visible()
    else:
        raise ValueError("Unsupported browser action.")

    return {
        "verified": verified,
        "current_url": page.url,
        "message": "Browser result verified." if verified else "Browser result not verified."
    }


def perform(action: Any, context: Any) -> Dict[str, Any]:
    from actions.browser_control import _registry
    browser = action.arguments.get("browser")
    kind = action.type.value if hasattr(action.type, "value") else str(action.type)

    if kind != "BrowserNavigate" and not _registry.has(browser):
        raise ValueError("No managed browser session. Navigate with BrowserNavigate first.")
    session = _registry.get(browser)

    async def run():
        page = await session._get_page()
        from core.agent_runtime import get_runtime
        title = await page.title()
        if get_runtime().screen.policy.blocked(context.active_process, title):
            raise PermissionError("The browser page is excluded from screen sharing.")
        if kind != "BrowserNavigate" and (
                not title or title.casefold() not in context.active_window_title.casefold()):
            raise ValueError("The managed browser page is not the shared window. Focus it before acting.")
        return await perform_on_page(action, page)

    return session.run(run(), timeout=action.timeout)
