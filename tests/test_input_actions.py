"""Keys, clicks, copy and paste: refused, confirmed and verified without touching a real PC."""
import json
from dataclasses import replace

import pytest

from core import confirm, input_keys
from core.agent_actions import Action
from core.agent_runtime import AgentRuntime
from core.input_keys import sequence
from core.screen_context import Element, ScreenContext, ScreenScope


class Desk:
    """A window with one edit field, and a clipboard."""

    def __init__(self):
        self.context = ScreenContext(window_handle=7, active_window_title="Notes", active_process="notes.exe",
                                     visible_elements=[Element("1", "Body", "Edit", (0, 0, 10, 10)),
                                                       Element("2", "Report", "ListItem", (0, 20, 10, 30))])
        self.value, self.clipboard, self.stamp, self.done = "", "hello\r\n", 1, []
        self.works = True

    def observe(self, *args, **kwargs):
        return replace(self.context, visible_elements=list(self.context.visible_elements))

    def perform(self, action, context, element):
        kind = action.type.value
        self.done.append(kind)
        if not self.works:
            return
        if kind == "Paste":
            self.value += self.clipboard
        elif kind == "Copy":
            self.stamp += 1
        else:
            self.context.visible_elements.append(Element("9", "Opened", "Text", (0, 40, 10, 50)))


@pytest.fixture
def desk(monkeypatch):
    desk, pending = Desk(), []
    runtime = AgentRuntime()
    runtime.screen.provider = desk
    runtime.screen.set_scope(ScreenScope.WINDOW)
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: pending.append((detail, run)) or "Pending")
    monkeypatch.setattr(runtime.executor, "_check_wrong_window_protection", lambda *a: True)
    monkeypatch.setattr(runtime.executor, "VERIFY_ATTEMPTS", 2)
    monkeypatch.setattr(runtime.executor.adapter, "field_value", lambda handle, element: desk.value)
    monkeypatch.setattr(input_keys, "clipboard_text", lambda: desk.clipboard)
    monkeypatch.setattr(input_keys, "clipboard_stamp", lambda: desk.stamp)
    desk.pending = pending
    desk.run = lambda kind, target, **more: json.loads(runtime.run({"type": kind, "target": target, **more}))
    return desk


SEEN = {"verification": "element_present", "expected_result": "Opened"}


@pytest.mark.parametrize("kind, target", [("PressKey", "enter"), ("Hotkey", "ctrl+s"),
                                          ("DoubleClickElement", "Report"), ("RightClickElement", "Report")])
def test_acts_only_after_confirmation_and_verifies(desk, kind, target):
    assert desk.run(kind, target, **SEEN)["status"] == "confirmation" and desk.done == []
    desk.pending[0][1]()
    assert desk.done == [kind]
    desk.works = False
    desk.context.visible_elements = desk.context.visible_elements[:2]
    desk.run(kind, target, **SEEN)
    assert "could not verify" in desk.pending[1][1]()


def test_an_expected_result_is_required(desk):
    assert "expected visible" in desk.run("PressKey", "enter")["message"]


def test_paste_shows_the_text_to_the_user_only(desk):
    result = desk.run("Paste", "Body")
    assert "hello" in desk.pending[0][0] and "hello" not in json.dumps(result)
    assert "hello" not in desk.pending[0][1]() and desk.value == "hello\r\n"


def test_clipboard_change_after_approval_stops_the_paste(desk):
    desk.run("Paste", "Body")
    desk.clipboard, desk.stamp = "something else", 2
    assert "changed after approval" in desk.pending[0][1]() and desk.done == []


def test_paste_that_changes_nothing_is_not_called_done(desk):
    desk.value, desk.works = "hello\r\n", False
    desk.run("Paste", "Body")
    assert "could not verify" in desk.pending[0][1]()


def test_copy_is_verified_by_the_clipboard(desk):
    assert desk.run("Copy", "Body")["status"] == "completed"
    desk.works = False
    assert desk.run("Copy", "")["status"] == "unverified"


def test_terminals_and_protected_windows_are_refused(desk):
    desk.context.active_process = "WindowsTerminal.exe"
    assert "terminal" in desk.run("Copy", "")["message"]
    desk.context.active_process = "notes.exe"
    desk.context.visible_elements.append(Element("3", "Password", "Edit", (0, 0, 1, 1), password=True))
    for kind, target in (("PressKey", "enter"), ("Hotkey", "ctrl+s"), ("Copy", "Body")):
        assert "protected field" in desk.run(kind, target, **SEEN)["message"]
    assert desk.done == [] and desk.pending == []


def test_key_notation():
    assert sequence("Hotkey", "Ctrl + Shift + S") == "^+s"
    assert sequence("PressKey", "page down") == "{PGDN}"


@pytest.mark.parametrize("kind, target", [
    ("Hotkey", "win+r"), ("Hotkey", "alt+f4"), ("Hotkey", "ctrl+v"), ("Hotkey", "ctrl+shift+v"), ("Hotkey", "s"),
    ("PressKey", "ctrl+s"), ("PressKey", "{ENTER}"), ("PressKey", "hello"), ("Hotkey", "ctrl++"), ("PressKey", "")])
def test_other_keys_are_refused(kind, target):
    with pytest.raises(ValueError):
        sequence(kind, target)


def test_actions_are_offered_to_the_ai():
    from actions.desktop_agent import TOOL
    from core.agent_runtime import DesktopAdapter
    offered = TOOL["parameters"]["properties"]["action"]["properties"]["type"]["enum"]
    assert set(offered) == DesktopAdapter.SUPPORTED
    assert Action.from_dict({"type": "Paste", "target": "Body"}).risk_level.name == "HIGH"
