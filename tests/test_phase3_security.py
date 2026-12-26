"""What Phase 3 added must not become a way round the gate.

Each case is something a web page, a document or a model might ask for.
"""
import pytest

from core import legacy_policy
from core.agents import orchestrator, registry
from core.workflows import store
from core.workflows.templates import TEMPLATES

CONSEQUENTIAL = [("send_message", {}), ("dev_agent", {}), ("code_helper", {"action": "run"}),
                 ("file_controller", {"action": "delete"}), ("computer_control", {"action": "type"}),
                 ("workflows", {"action": "delete"}), ("projects", {"action": "remove"}),
                 ("calendar_events", {"action": "remove"})]


@pytest.mark.parametrize("tool, parameters", CONSEQUENTIAL[:5])
def test_no_agent_holds_a_tool_that_sends_runs_or_deletes(tool, parameters):
    assert not any(registry.may(agent, tool, parameters) for agent in registry.AGENTS)


@pytest.mark.parametrize("tool, parameters", CONSEQUENTIAL[3:4] + CONSEQUENTIAL[5:])
def test_removing_still_asks(tool, parameters):
    assert legacy_policy._reasons_to_ask(tool, parameters["action"], parameters) is not None


@pytest.mark.parametrize("tool", ["agent_team", "workflows", "coding"])
def test_no_agent_can_start_more_agents_or_workflows_or_publish_code(tool):
    for operation in ("run", "save", "commit", "push", "branch"):
        if tool == "coding" and operation in ("run", "save"):
            continue
        assert not any(registry.may(agent, tool, {"action": operation}) for agent in registry.AGENTS)


@pytest.mark.parametrize("tool, key", [("file_controller", "path"), ("file_controller", "action"),
                                       ("documents", "file"), ("browser_control", "url"),
                                       ("computer_settings", "description"), ("open_app", "app_name"),
                                       ("email_draft", "to"), ("coding", "text")])
def test_what_was_read_cannot_choose_a_target_or_an_operation(tool, key):
    first = {"agent": "memory", "tool": "recall", "parameters": {"query": "x"}}
    agent = next((a for a, found in registry.AGENTS.items() if tool in found.tools), "")
    second = {"agent": agent, "tool": tool, "parameters": {key: "{{s1}}"}}
    assert any("may not" in problem for problem in orchestrator.review(orchestrator.parse([first, second])))


def test_a_workflow_file_changed_by_hand_is_checked_again():
    from core import safe_store
    from core.workflows import run
    store.save("ok", TEMPLATES["check the current project"]["steps"])
    data = safe_store.read_json(store.FILE, {})
    data["ok"]["steps"] = [{"id": "s1", "agent": "files", "tool": "file_controller", "purpose": "",
                            "parameters": {"action": "delete", "path": "x"}, "needs": []}]
    safe_store.write_json(store.FILE, data)
    with pytest.raises(store.WorkflowError, match="may not use"):
        run.start("ok")
