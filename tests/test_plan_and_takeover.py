"""Safety rules of the executor, multi-step plans and takeover detection."""
import json
from dataclasses import replace

import pytest

from core import confirm
from core.agent_actions import Action
from core.agent_runtime import AgentRuntime
from core.screen_context import Element, ScreenContext, ScreenScope
from core.takeover import TakeoverDetector, VK_ESCAPE


class Provider:
    def __init__(self):
        self.context = ScreenContext(window_handle=7, active_window_title="Example", visible_elements=[
            Element("1", "Send", "Button", (0, 0, 10, 10)),
            Element("2", "Password", "Edit", (0, 20, 10, 30), password=True)])
        self.performed = []

    def observe(self, *args, **kwargs):
        return replace(self.context)

    def perform(self, action, context, element):
        self.performed.append(action.target_str)


@pytest.fixture
def runtime(monkeypatch):
    pending = []
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: pending.append(run) or "Pending")
    value = AgentRuntime()
    value.screen.provider = Provider()
    value.screen.set_scope(ScreenScope.WINDOW)
    value.pending = pending
    return value


def click(name):
    return {"type": "ClickElement", "target": name, "verification": "element_present", "expected_result": name}


def test_risky_click_waits_for_confirmation(runtime):
    result = json.loads(runtime.run(click("Send")))
    assert result["status"] == "confirmation"
    assert runtime.screen.provider.performed == []
    runtime.pending[0]()
    assert runtime.screen.provider.performed == ["Send"]


def test_password_field_is_refused(runtime, monkeypatch):
    # The fake window handle is not a real window; its check is tested elsewhere.
    monkeypatch.setattr(runtime.executor, "_check_wrong_window_protection", lambda *args: True)
    step = {"type": "TypeText", "target": "Password", "arguments": {"text": "x"}}
    assert json.loads(runtime.run(step))["status"] == "failed"
    assert runtime.screen.provider.performed == []


def test_request_cannot_set_its_own_risk():
    with pytest.raises(ValueError):
        Action.from_dict({"type": "ClickElement", "target": "Send", "risk_level": 0})


def test_plan_stops_for_confirmation_then_continues(runtime):
    result = json.loads(runtime.run_plan([click("Send"), {"type": "ReadWindow", "target": ""}]))
    assert result["status"] == "confirmation" and result["completed_steps"] == 0
    runtime.pending[0]()
    assert runtime.screen.provider.performed == ["Send"]
    assert runtime.plan_active is False


def test_dry_run_touches_nothing(runtime):
    result = json.loads(runtime.run_plan([click("Send")], dry_run=True))
    assert result["steps"][0]["needs_confirmation"] is True
    assert runtime.screen.provider.performed == [] and runtime.pending == []


def test_stopped_plan_runs_no_steps(runtime):
    runtime.control("stop")
    result = json.loads(runtime.run_plan([{"type": "ReadWindow", "target": ""}]))
    assert result["status"] == "stopped" and result["completed_steps"] == 0


def test_takeover_decisions():
    detector = TakeoverDetector()
    detector.arm(0.0)
    assert detector.key(VK_ESCAPE, True, 0.1) is None
    assert detector.mouse(0, 0, False, False, 0.5) is None      # grace period
    assert detector.mouse(0, 0, False, False, 2.0) is None      # origin
    assert detector.mouse(100, 0, False, False, 2.1) == "pause"
    assert detector.key(VK_ESCAPE, False, 3.0) == "pause"
    assert detector.key(VK_ESCAPE, False, 3.3) == "stop"
    detector.set_acting(True)
    assert detector.mouse(500, 500, False, False, 4.0) is None
