"""Runs are recorded without their content; proposals are applied only on approval and can be taken back."""
import json

import pytest

from core import improve, observe
from core.workflows import store


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    monkeypatch.setattr(observe, "FILE", tmp_path / "observations.json")
    monkeypatch.setattr(store, "FILE", tmp_path / "workflows.json")
    monkeypatch.setattr(store, "RUNS_FILE", tmp_path / "runs.json")
    monkeypatch.setattr(improve, "FILE", tmp_path / "versions.json")


SEARCH = {"agent": "research", "tool": "web_search", "parameters": {"query": "x"}}


def record(tool="web_search", status="done", code="", seconds=1.0, run="plan", tries=1):
    observe.record(run=run, agent="research", tool=tool, operation="", status=status, code=code,
                   seconds=seconds, tries=tries)


def test_a_record_holds_names_and_numbers_only(tmp_path):
    observe.record(run="my run sk-abcdefghijklmnopqrstu", agent="a", tool="t", operation="o", status="failed",
                   code="tool_error", seconds=1.23456, tries=2)
    [entry] = observe.entries()
    assert set(entry) == {"at", "run", "agent", "tool", "operation", "status", "code", "seconds", "tries", "n"}
    assert "sk-abc" not in observe.FILE.read_text(encoding="utf-8") and entry["seconds"] == 1.235


def test_history_can_be_searched(tmp_path):
    record(), record(tool="documents", status="failed", code="timeout")
    assert [e["tool"] for e in observe.entries("timeout")] == ["documents"]
    assert observe.summary()["web_search"]["done"] == 1
    assert "documents: failed (timeout)" in observe.describe("documents")


def test_recurring_failures_and_slow_stages_are_found_from_enough_runs():
    record(status="failed", code="timeout")
    assert improve.findings() == [], "one failure is not a pattern"
    for _ in range(3):
        record(status="failed", code="timeout")
    record(tool="research", seconds=90), record(tool="research", seconds=100), record(tool="research", seconds=80)
    said = " | ".join(improve.findings())
    assert "web_search failed 4 of 4" in said and "timeout" in said and "research is slow" in said


def test_a_repeated_step_is_proposed_applied_and_rolled_back():
    steps = [{**SEARCH, "id": "s1"}, {**SEARCH, "id": "s2"}, {"agent": "research", "tool": "write", "id": "s3",
             "parameters": {"instruction": "sum {{s1}}"}, "needs": []}]
    store.save("news", steps)
    [proposal] = improve.proposals()
    assert proposal["workflow"] == "news" and proposal["remove"] == ["s2"]
    assert len(store.find("news")["steps"]) == 3, "proposing changes nothing"
    improve.apply("news")
    assert [s["tool"] for s in store.find("news")["steps"]] == ["web_search", "write"]
    assert improve.proposals() == [] and "version 2" in improve.versions("news")
    improve.rollback("news")
    assert len(store.find("news")["steps"]) == 3
    with pytest.raises(improve.ImproveError):
        improve.rollback("news")


def test_a_step_something_needs_is_not_proposed_for_removal():
    store.save("two", [{**SEARCH, "id": "s1"}, {**SEARCH, "id": "s2"},
                       {"agent": "research", "tool": "write", "id": "s3", "parameters": {"instruction": "{{s2}}"}}])
    assert improve.proposals() == []


def test_a_worse_version_is_reported_as_a_regression():
    store.save("daily", [{**SEARCH, "id": "s1"}, {**SEARCH, "id": "s2"}])
    for _ in range(3):
        record(run="daily", seconds=2)
    improve.apply("daily")
    assert improve.regressions() == [], "not enough runs of the new version yet"
    for _ in range(3):
        record(run="daily", status="failed", code="tool_error", seconds=9)
    [said] = improve.regressions()
    assert "daily" in said and "roll" in said.lower()


def test_running_a_plan_leaves_records(tmp_path, monkeypatch):
    from core import jobs, untrusted
    from core.agents import checkpoint, orchestrator
    monkeypatch.setattr(checkpoint, "FILE", tmp_path / "unfinished.json")
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: untrusted.Failed("no"))
    steps = orchestrator.parse([SEARCH])
    with pytest.raises(jobs.JobError):
        orchestrator.execute(jobs.Job("agents", "goal"), "private goal text", steps)
    [entry] = observe.entries()
    assert (entry["tool"], entry["status"], entry["run"]) == ("web_search", "failed", "plan")
    assert "private goal text" not in json.dumps(entry)


def test_only_a_pointless_repeat_is_proposed():
    louder = {"agent": "desktop", "tool": "computer_settings", "parameters": {"action": "volume_up"}}
    store.save("louder", [{**louder, "id": "s1"}, {**louder, "id": "s2"}])
    look = {"agent": "files", "tool": "file_controller", "parameters": {"action": "list", "path": "downloads"}}
    move = {"agent": "files", "tool": "file_controller",
            "parameters": {"action": "move", "path": "downloads/a", "destination": "documents"}}
    store.save("before and after", [{**look, "id": "s1"}, {**move, "id": "s2"}, {**look, "id": "s3"}])
    assert improve.proposals() == []


def test_an_older_or_hand_edited_record_does_not_stop_recording():
    from core import safe_store
    safe_store.write_json(observe.FILE, {"steps": [{"tool": "x"}]})
    record()
    assert observe.entries()[0]["n"] == 2 and observe.last() == 2
