"""What other AI providers know, and what survives a restart."""
import asyncio
from datetime import datetime

import pytest

from core.providers import claude, context, history, openai_compat
from core.providers.chat_agent import ChatAgent


@pytest.fixture
def sent(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "chat.json")
    bodies = []

    def openai(url, body, headers=None, timeout=0):
        bodies.append(body)
        return {"choices": [{"message": {"content": "noted"}}], "message": {"role": "assistant", "content": "noted"}}

    def anthropic(url, body, headers=None, timeout=0):
        bodies.append(body)
        return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "noted"}]}
    monkeypatch.setattr(openai_compat, "post_json", openai)
    monkeypatch.setattr(claude, "post_json", anthropic)
    return bodies


def ask(agent, provider, text, **more):
    return asyncio.run(agent.ask(provider, text, [], **more))


def test_context_has_date_name_and_facts_even_with_braces():
    text = context.build({"user_name": "Asha"}, {"identity": {"city": {"value": "{Kochi}"}}}, datetime(2026, 12, 24, 9, 5))
    assert "Thursday, 24 December 2026, 09:05" in text and "Asha" in text and "{Kochi}" in text


def test_context_reaches_the_provider(sent):
    ask(ChatAgent(None), claude.Claude("k"), "hi", context="It is {today}.")
    assert sent[0]["system"].endswith("It is {today}.")


@pytest.mark.parametrize("make", [lambda: claude.Claude("k"), lambda: openai_compat.OpenAI("k", "m"),
                                  lambda: openai_compat.Ollama("m")])
def test_conversation_resumes_after_restart(sent, make):
    ask(ChatAgent(None), make(), "my cat is Miso")
    ask(ChatAgent(None), make(), "what is my cat called?")
    assert "Miso" in str(sent[1]["messages"]) and "noted" in str(sent[1]["messages"])


def test_local_chat_is_not_sent_to_a_cloud_provider(sent):
    agent = ChatAgent(None)
    ask(agent, openai_compat.Ollama("m"), "secret plan")
    ask(agent, openai_compat.OpenAI("k", "m"), "hi")
    ask(ChatAgent(None), openai_compat.Ollama("m", "https://example.com"), "hi")
    assert "secret" not in str(sent[1:])


def test_clear_reaches_a_running_agent(sent):
    agent, provider = ChatAgent(None), openai_compat.OpenAI("k", "m")
    ask(agent, provider, "secret")
    history.clear()
    ask(agent, provider, "hi")
    assert "secret" not in str(sent[1])


def test_clear_during_a_request_is_not_undone(sent, monkeypatch):
    def slow(url, body, headers=None, timeout=0):
        history.clear()
        return {"choices": [{"message": {"content": "ok"}}]}
    monkeypatch.setattr(openai_compat, "post_json", slow)
    ask(ChatAgent(None), openai_compat.OpenAI("k", "m"), "secret")
    assert not history.HISTORY_FILE.exists()


def test_long_chat_keeps_its_recent_part(sent):
    agent, provider = ChatAgent(None), openai_compat.OpenAI("k", "m")
    for number in range(5):
        ask(agent, provider, f"line {number}", max_turns=4)
    said = str(sent[4]["messages"])
    assert "line 3" in said and "line 0" not in said


def test_only_clear_commands_clear():
    assert history.is_clear_command("Clear conversation history.")
    assert not history.is_clear_command("clear conversation history with Ravi")
