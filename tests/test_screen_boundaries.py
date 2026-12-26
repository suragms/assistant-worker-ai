"""Nothing outside what is shared is looked at, and what was on screen is never searched for."""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from actions import computer_control
from core.agents import orchestrator
from core.screen_context import ScreenContext, ScreenScope


def jpeg(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height)).save(buffer, "JPEG")
    return buffer.getvalue()


def shared(monkeypatch, **context):
    seen = {}

    def observe(force=False, screenshot=False):
        return ScreenContext(scope=ScreenScope.WINDOW.value, window_handle=7, **context)

    monkeypatch.setattr(computer_control, "_get_api_key", lambda: "test-key")
    monkeypatch.setattr(computer_control, "_screen", lambda: SimpleNamespace(observe=observe))
    monkeypatch.setattr(computer_control, "_window_rect", lambda handle: (100, 200, 900, 800))
    monkeypatch.setattr(computer_control, "_locate", lambda picture, size, what: seen.update(size=size) or (200, 150))
    return seen


def test_only_the_shared_window_is_sent_and_the_point_is_on_screen(monkeypatch):
    seen = shared(monkeypatch, screenshot=jpeg(400, 300))  # the picture is half the window's size
    assert computer_control._screen_find("the Save button") == (500, 500)
    assert seen["size"] == (400, 300)


def test_no_picture_means_nothing_is_sent(monkeypatch):
    seen = shared(monkeypatch, privacy_flags=["excluded_window"])
    assert computer_control._screen_find("x") is None and seen == {}


def test_a_point_outside_the_window_is_refused(monkeypatch):
    shared(monkeypatch, screenshot=jpeg(400, 300))
    monkeypatch.setattr(computer_control, "_locate", lambda *a: (5000, 10))
    assert computer_control._screen_find("x") is None


@pytest.mark.parametrize("operation", ["observe", "diagnose"])
def test_what_was_on_screen_may_not_go_into_a_search(operation):
    steps = orchestrator.parse([
        {"agent": "desktop", "tool": "desktop_agent", "parameters": {"operation": operation}},
        {"agent": "research", "tool": "web_search", "parameters": {"query": "{{s1}}"}}])
    assert any("web search" in problem for problem in orchestrator.review(steps))
