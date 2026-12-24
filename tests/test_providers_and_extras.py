"""Providers, routines, window phrases and the MCP server, with no network or clicks."""
import asyncio

import pytest

from core import routines, window_commands
from core.providers import base, build_provider, claude, openai_compat
from core.providers.base import ProviderError
from core.providers.chat_agent import ChatAgent


@pytest.fixture(autouse=True)
def own_history(tmp_path, monkeypatch):
    from core.providers import history
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "chat_history.json")


TOOLS = [{"name": "lookup", "description": "Look up",
          "parameters": {"type": "OBJECT", "properties": {"type": {"type": "STRING"}}}}]


def test_schema_is_converted_for_other_providers():
    schema = base.parameters_of(TOOLS[0])
    assert schema == {"type": "object", "properties": {"type": {"type": "string"}}}


def test_claude_tool_loop_replays_blocks_and_returns_results_together(monkeypatch):
    first = [{"type": "thinking", "thinking": "", "signature": "s"},
             {"type": "tool_use", "id": "a", "name": "lookup", "input": {}},
             {"type": "tool_use", "id": "b", "name": "lookup", "input": {}}]
    replies = [{"stop_reason": "tool_use", "content": first},
               {"stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}]
    sent = []

    def fake(url, body, headers=None, timeout=0):
        sent.append([dict(m) for m in body["messages"]])
        return replies.pop(0)

    monkeypatch.setattr(claude, "post_json", fake)

    async def run_tool(call):
        return f"result {call.id}", False

    agent = ChatAgent(run_tool)
    reply = asyncio.run(agent.ask(claude.Claude("k"), "hi", TOOLS))
    assert reply == "done"
    assert sent[1][1]["content"] == first
    assert [r["tool_use_id"] for r in sent[1][2]["content"]] == ["a", "b"]


def test_openai_bad_arguments_and_unknown_tools_never_run(monkeypatch):
    calls = [{"id": "1", "type": "function", "function": {"name": "lookup", "arguments": "{oops"}},
             {"id": "2", "type": "function", "function": {"name": "other", "arguments": "{}"}}]
    replies = [{"choices": [{"message": {"content": None, "tool_calls": calls}}]},
               {"choices": [{"message": {"content": "ok"}}]}]
    monkeypatch.setattr(openai_compat, "post_json", lambda *a, **k: replies.pop(0))
    ran = []

    async def run_tool(call):
        ran.append(call)
        return "x", False

    agent = ChatAgent(run_tool)
    assert asyncio.run(agent.ask(openai_compat.OpenAI("k", "m"), "hi", TOOLS)) == "ok"
    assert not ran


def test_failed_request_leaves_history_clean(monkeypatch):
    def fail(*a, **k):
        raise ProviderError("down")

    monkeypatch.setattr(claude, "post_json", fail)
    agent = ChatAgent(None)
    with pytest.raises(ProviderError):
        asyncio.run(agent.ask(claude.Claude("k"), "hi", TOOLS))
    assert agent.messages == [] and not agent.busy


def test_keys_are_not_sent_over_plain_http():
    with pytest.raises(ProviderError):
        openai_compat.OpenAI("k", "m", "http://example.com")
    openai_compat.OpenAI("", "m", "http://localhost:8000/v1")
    with pytest.raises(ProviderError):
        build_provider({"ai_provider": "claude"})


def test_routines_save_and_refuse_point_clicks(tmp_path, monkeypatch):
    monkeypatch.setattr(routines, "ROUTINES_FILE", tmp_path / "routines.json")
    step = {"type": "OpenApplication", "target": "notepad"}
    assert "Saved" in routines.save("Morning  Notes", [step])
    assert routines.get("morning notes") == [step]
    assert "cannot be saved" in routines.save("p", [{"type": "ClickPoint"}])
    assert "Deleted" in routines.delete("morning notes")
    assert routines.get("morning notes") is None


def test_window_and_hinglish_phrases_match_only_exactly():
    assert window_commands.layout_for("Window left karo.") == "left"
    assert window_commands.normalize("रुको") == "pause"
    assert window_commands.layout_for("how do I snap left in Windows") is None


def test_mcp_lists_one_tool_and_refuses_unlisted_operations():
    from core import mcp_server
    listed = mcp_server.handle({"id": 1, "method": "tools/list"})["result"]["tools"]
    assert [t["name"] for t in listed] == ["desktop_agent"]
    result = mcp_server.handle({"id": 2, "method": "tools/call",
                                "params": {"name": "desktop_agent",
                                           "arguments": {"operation": "screen_off"}}})["result"]
    assert result["isError"]
    assert mcp_server.handle({"method": "notifications/initialized"}) is None
