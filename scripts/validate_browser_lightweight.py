"""Exercise the existing browser adapter on a private local HTML fixture."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def check():
    from playwright.async_api import async_playwright
    from core.browser_agent import perform_on_page
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.set_content('<input id="field"><input id="password" type="password">'
                                   '<button id="go" onclick="document.querySelector(\'#done\').hidden=false">Continue</button>'
                                   '<div id="done" hidden>Verified</div>')
            def action(kind, target, arguments=None, verification="", expected_result=""):
                return SimpleNamespace(type=kind, target=target, arguments=arguments or {}, timeout=5,
                                       verification=verification, expected_result=expected_result)
            filled = await perform_on_page(action("BrowserType", "#field", {"text": "fixed fixture"}), page)
            clicked = await perform_on_page(action("BrowserClick", "#go", verification="element_present", expected_result="#done"), page)
            refused = False
            try:
                await perform_on_page(action("BrowserType", "#password", {"text": "refused"}), page)
            except PermissionError:
                refused = True
            return {"status": "passed" if filled["verified"] and clicked["verified"] and refused else "failed",
                    "fill_verified": filled["verified"], "click_verified": clicked["verified"],
                    "password_refused": refused, "external_navigation": False}
        finally:
            await browser.close()


if __name__ == "__main__":
    try:
        report = asyncio.run(check())
    except Exception as exc:
        report = {"status": "failed", "exception_type": type(exc).__name__}
    path = ROOT / "reports" / "lightweight-browser-verification.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))
