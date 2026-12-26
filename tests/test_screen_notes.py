"""Notes about what was on screen are kept only after the user allows them, and can be removed."""
from types import SimpleNamespace

import pytest

from actions import desktop_agent as module
from core import confirm
from core.knowledge import screen_notes
from core.screen_context import Element, ScreenContext, ScreenContextEngine, ScreenScope


class Provider:
    def observe(self, scope, policy, screenshot=False):
        return ScreenContext(active_process="code.exe", active_window_title="private.py",
                             visible_elements=[Element("1", "Build failed", "Text", (0, 0, 1, 1))])


@pytest.fixture
def asked(monkeypatch):
    screen = ScreenContextEngine(Provider())
    screen.set_scope(ScreenScope.WINDOW)
    monkeypatch.setattr(module, "get_runtime", lambda: SimpleNamespace(screen=screen, emit=lambda e: None))
    waiting = []

    def request(key, title, detail, run, **more):
        waiting.append((detail, run))
        return "Asked on screen."

    monkeypatch.setattr(confirm, "request", request)
    return waiting


def test_a_note_is_saved_only_when_allowed_and_shown_with_the_next_diagnosis(asked):
    module.desktop_agent({"operation": "remember", "text": "Fixed by installing the shop package"})
    assert screen_notes.notes() == []
    detail, allow = asked[0]
    assert "installing the shop package" in detail and "Build failed" in detail and "private.py" not in detail
    allow()
    [note] = screen_notes.notes("code.exe")
    assert note["problem"] == "Build failed"
    assert "installing the shop package" in module.desktop_agent({"operation": "diagnose"})
    assert screen_notes.remove(note["id"]) and screen_notes.notes() == []


def test_secrets_are_not_offered_for_keeping(asked):
    assert "not kept" in module.desktop_agent({"operation": "remember", "text": "password is hunter2secret"})
    assert asked == []


def test_nothing_is_noted_while_the_screen_is_not_shared(monkeypatch, asked):
    module.get_runtime().screen.set_scope(ScreenScope.OFF)
    module.desktop_agent({"operation": "remember", "text": "anything"})
    assert asked == []


def test_the_oldest_notes_give_way(monkeypatch):
    monkeypatch.setattr(screen_notes, "KEPT", 3)
    for number in range(5):
        screen_notes.add("a.exe", f"note {number}")
    assert [n["note"] for n in screen_notes.notes()] == ["note 4", "note 3", "note 2"]
    screen_notes.forget_all()
    assert screen_notes.notes() == []
