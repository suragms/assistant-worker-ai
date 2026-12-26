"""Replies written in pieces: put together as they would arrive whole, spoken as they come.

The services' streams are stand-ins with the documented event shapes; no real service is called.
"""
import asyncio
import json

import pytest

from core import window_focus
from core.providers import base, chat_agent, claude, openai_compat
from core.providers.base import ProviderError
from core.speech_chunks import Sentences


class Response:
    def __init__(self, lines, status=200):
        self.lines, self.status_code, self.headers, self.closed = lines, status, {}, False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.closed = True

    def iter_lines(self):
        yield from (line.encode() for line in self.lines)

    def json(self):
        return {"error": {"message": "nope"}}


def serve(monkeypatch, lines, status=200):
    sent, response = [], Response(lines, status)
    monkeypatch.setattr(base.requests, "post", lambda url, **kw: sent.append(kw["json"]) or response)
    return sent, response


def sse(*events):
    return [line for e in events for line in (f"event: {e.get('type', 'message')}", "data: " + json.dumps(e), "")]


def test_openai_pieces_become_text_and_a_tool_call(monkeypatch):
    def delta(d, finish=None):
        return {"choices": [{"delta": d, "finish_reason": finish}]}

    sent, _ = serve(monkeypatch, sse(
        delta({"content": "Let me "}), delta({"content": "look."}),
        delta({"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "file_controller", "arguments": '{"act'}}]}),
        delta({"tool_calls": [{"index": 0, "function": {"arguments": 'ion": "list"}'}}]}),
        delta({}, "tool_calls")) + ["data: [DONE]"])
    heard, messages = [], []
    reply = openai_compat.OpenAI("k", "m").complete("s", messages, [], heard.append)
    assert sent[0]["stream"] is True and heard == ["Let me ", "look."] and reply.text == "Let me look."
    assert reply.calls[0].args == {"action": "list"} and messages[0]["tool_calls"][0]["id"] == "c1"


def test_ollama_pieces_and_an_unfinished_stream(monkeypatch):
    serve(monkeypatch, [json.dumps({"message": {"content": "Hi "}}), json.dumps({"message": {"content": "there"}}),
                        json.dumps({"done": True, "message": {"content": ""}})])
    assert openai_compat.Ollama("m").complete("s", [], [], lambda p: None).text == "Hi there"
    serve(monkeypatch, [json.dumps({"message": {"content": "Hi "}})])
    with pytest.raises(ProviderError, match="cut off"):
        openai_compat.Ollama("m").complete("s", [], [], lambda p: None)


def test_claude_blocks_are_rebuilt_exactly(monkeypatch):
    def block(index, start, *deltas):
        return ([{"type": "content_block_start", "index": index, "content_block": start}]
                + [{"type": "content_block_delta", "index": index, "delta": d} for d in deltas]
                + [{"type": "content_block_stop", "index": index}])

    serve(monkeypatch, sse(
        {"type": "message_start", "message": {"model": "claude-opus-5-6"}},
        *block(0, {"type": "thinking", "thinking": "", "signature": ""},
               {"type": "thinking_delta", "thinking": "hm"}, {"type": "signature_delta", "signature": "SIG"}),
        *block(1, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Looking."}),
        *block(2, {"type": "tool_use", "id": "t1", "name": "file_controller", "input": {}},
               {"type": "input_json_delta", "partial_json": '{"action":'},
               {"type": "input_json_delta", "partial_json": '"list"}'}),
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}, {"type": "message_stop"}))
    messages = []
    reply = claude.Claude("k").complete("s", messages, [], lambda p: None)
    assert messages[0]["content"] == [
        {"type": "thinking", "thinking": "hm", "signature": "SIG"}, {"type": "text", "text": "Looking."},
        {"type": "tool_use", "id": "t1", "name": "file_controller", "input": {"action": "list"}}]
    assert reply.text == "Looking." and reply.calls[0].args == {"action": "list"}


def test_a_refused_request_and_a_stop_close_the_stream(monkeypatch):
    serve(monkeypatch, [], status=401)
    with pytest.raises(ProviderError) as caught:
        openai_compat.OpenAI("k", "m").complete("s", [], [], lambda p: None)
    assert caught.value.kind == "key"
    _, response = serve(monkeypatch, sse({"choices": [{"delta": {"content": "a"}}]}))

    def stop(piece):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        openai_compat.OpenAI("k", "m").complete("s", [], [], stop)
    assert response.closed


def test_a_reply_half_spoken_is_not_asked_for_again():
    calls = []

    class Flaky:
        model = "m"

        def user_message(self, text, image):
            return {"role": "user", "content": text}

        def complete(self, system, messages, tools, on_text=None):
            calls.append(1)
            on_text("Half a sen")
            raise ProviderError("Lost the connection.", "network")

    with pytest.raises(ProviderError):
        asyncio.run(chat_agent.ChatAgent(None).ask(Flaky(), "hi", [], on_text=lambda p: None))
    assert calls == [1]


def test_the_first_sentence_is_spoken_at_once_then_longer_pieces():
    said = []
    sentences = Sentences(said.append)
    for piece in ["Here is the ans", "wer. It has ", "more. And more. ", "x" * 250 + ". The end"]:
        sentences.feed(piece)
    assert said[0] == "Here is the answer."
    sentences.finish()
    assert len(said) == 3 and said[-1] == "The end"
    assert " ".join(said) == " ".join(sentences.text.split())


def test_open_windows_are_listed_without_our_own(monkeypatch):
    from types import SimpleNamespace
    import os
    windows = {1: ("Editor", 10, False), 2: ("", 11, False), 3: ("Mine", os.getpid(), False), 4: ("Mail", 12, True)}
    api = SimpleNamespace(top=lambda: 1, below=lambda h: h + 1 if h < 4 else 0, title=lambda h: windows[h][0],
                          visible=lambda h: True, process=lambda h: windows[h][1], class_name=lambda h: "App",
                          tool_window=lambda h: False, cloaked=lambda h: False, minimized=lambda h: windows[h][2])
    monkeypatch.setattr(window_focus, "_api", lambda: api)
    assert window_focus.open_windows() == [("Editor", False), ("Mail", True)]
