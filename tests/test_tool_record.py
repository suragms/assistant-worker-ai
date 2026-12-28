"""Every tool run leaves the same record, whichever way it was asked for; a read cannot hang for ever."""
import threading

import pytest

from core import confirm, legacy_policy, observe, tool_catalog
from core.untrusted import Failed


def _latest():
    return observe.entries(limit=1)[0]


def test_a_direct_tool_call_is_recorded_without_what_was_asked():
    legacy_policy.guarded_call("weather_report", {"city": "Secretville"}, lambda: "Sunny")
    entry = _latest()
    assert (entry["run"], entry["tool"], entry["status"]) == ("chat", "weather_report", "done")
    assert "Secretville" not in str(entry) and "Sunny" not in str(entry)


def test_a_failure_and_a_crash_are_recorded_as_failed():
    legacy_policy.guarded_call("weather_report", {}, lambda: Failed("no network"))
    assert _latest()["status"] == "failed"
    with pytest.raises(ValueError):
        legacy_policy.guarded_call("weather_report", {}, lambda: (_ for _ in ()).throw(ValueError("x")))
    assert (_latest()["status"], _latest()["code"]) == ("failed", "exception")


def test_a_plan_step_is_not_recorded_twice():
    with observe.in_plan():
        legacy_policy.guarded_call("weather_report", {}, lambda: "ok")
    assert observe.entries() == []


def test_a_change_that_needs_a_yes_is_recorded_when_asked_and_when_done(monkeypatch):
    from core.agent_runtime import get_runtime
    held = {}
    get_runtime().begin_request()  # an earlier stop must not decide this one
    confirm.resolve(False)
    monkeypatch.setattr(confirm, "_show_cb", lambda *a: None)
    real = confirm.request
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run, **kw: (
        held.update(run=run), real(key, title, detail, run, **kw))[1])
    try:
        legacy_policy.guarded_call("file_controller", {"action": "delete", "path": "a"}, lambda: "Deleted")
        assert (_latest()["tool"], _latest()["status"]) == ("file_controller", "asked")
        held["run"]()
        assert (_latest()["operation"], _latest()["status"]) == ("delete", "done")
    finally:
        confirm.resolve(False)


def test_a_read_that_hangs_is_given_up(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(legacy_policy, "time_limit", lambda name, parameters: 0.05)
    answer = legacy_policy.guarded_call("weather_report", {}, lambda: release.wait(5) and "late")
    release.set()
    assert isinstance(answer, Failed) and "too long" in answer
    assert _latest()["code"] == "timeout"


def test_only_reads_have_a_time_limit():
    assert legacy_policy.time_limit("weather_report", {}) > 0
    assert legacy_policy.time_limit("file_controller", {"action": "read"}) > 0
    assert legacy_policy.time_limit("file_controller", {"action": "delete"}) is None
    assert legacy_policy.time_limit("some_new_tool", {}) is None


def test_the_catalogue_describes_every_registered_tool():
    from core.action_loader import discover_actions
    from core.paths import resource_path
    registry = discover_actions(resource_path("actions"))
    entries = tool_catalog.catalogue(registry)
    assert {e["name"] for e in entries} == registry.names()
    files = next(e for e in entries if e["name"] == "file_controller")
    assert files["risk"] == "changes, some ask first" and "files" in files["agents"]
    assert files["input"]["type"] == "OBJECT" and "delete" in files["asks"] and "read" not in files["asks"]
    assert next(e for e in entries if e["name"] == "weather_report")["risk"] == "reads only"
    assert "file_controller" in tool_catalog.describe(registry)


def test_everyday_calls_do_not_push_workflow_history_out(monkeypatch):
    monkeypatch.setattr(observe, "KEPT", 6)
    monkeypatch.setattr(observe, "KEPT_CHAT", 3)
    observe.record(run="Morning", agent="a", tool="t", operation="", status="done", code="", seconds=1)
    for _ in range(10):
        observe.direct("weather_report", "", "done", "", 0.1)
    runs = [e["run"] for e in observe.entries()]
    assert runs == ["chat", "chat", "chat", "Morning"]
