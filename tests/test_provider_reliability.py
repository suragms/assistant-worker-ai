"""What happens when an AI service is busy, silent, rejects a key or lets another model answer."""
import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
import requests

from core.providers import base, bridge, build_provider, chat_agent, claude, describe, health
from core.providers.base import ProviderError
from core.providers.chat_agent import ChatAgent


@pytest.fixture(autouse=True)
def quick(tmp_path, monkeypatch):
    from core.providers import history
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "chat_history.json")
    monkeypatch.setattr(chat_agent, "BACKOFF", (0, 0))


class Answer:
    """What `requests` hands back."""

    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Service:
    """A provider that does what it is told, one outcome for each call."""
    model = "m"

    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def user_message(self, text, image):
        return {"role": "user", "content": text}

    def complete(self, system, messages, tools):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        messages.append({"role": "assistant", "content": outcome})
        return base.Reply(outcome)


def web(monkeypatch, pages):
    """Answers by the end of the address. Returns what was asked, with the headers sent."""
    asked = []

    def fetch(url, **more):
        asked.append((url, more.get("headers") or {}))
        for ending, answer in pages.items():
            if url.split("?")[0].endswith(ending):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return Answer(404, {"error": {"message": "nothing here"}})

    monkeypatch.setattr(base.requests, "get", fetch)
    monkeypatch.setattr(base.requests, "post", fetch)
    return asked


def failure(monkeypatch, answer):
    web(monkeypatch, {"/chat": answer})
    with pytest.raises(ProviderError) as caught:
        base.post_json("https://api.example.com/chat", {})
    return caught.value


# ── Telling errors apart ─────────────────────────────────────────────────────

@pytest.mark.parametrize("status, body, kind", [
    (401, {"error": {"message": "Incorrect API key provided: not-a-re**-key"}}, "key"),
    (403, {"error": {"message": "no access"}}, "key"),
    (400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                     "message": "API key not valid. Please pass a valid API key."}}, "key"),
    (404, {"error": "model 'x' not found, try pulling it first"}, "model"),
    (429, {"error": {"type": "rate_limit_error", "message": "slow down"}}, "rate_limit"),
    (429, {"error": {"code": "insufficient_quota", "message": "You exceeded your current quota"}}, "quota"),
    (402, {"error": {"type": "billing_error", "message": "no credit"}}, "quota"),
    (500, None, "server"),
    (503, ValueError("not json"), "server"),
    (529, {"error": {"type": "overloaded_error", "message": "Overloaded"}}, "server"),
    (400, {"error": {"type": "invalid_request_error", "message": "too long"}}, "request"),
])
def test_errors_are_told_apart(monkeypatch, status, body, kind):
    error = failure(monkeypatch, Answer(status, body))
    assert error.kind == kind and str(status) in str(error) and "api.example.com" in str(error)
    assert error.retryable == (kind in ("rate_limit", "server"))
    if kind == "key":
        assert "not-a-re" not in str(error)  # a service may quote part of the key back


@pytest.mark.parametrize("raised, kind", [(requests.ConnectionError(), "network"),
                                          (requests.ConnectTimeout(), "network"),
                                          (requests.ReadTimeout(), "timeout")])
def test_no_connection_is_told_apart_from_no_answer(monkeypatch, raised, kind):
    error = failure(monkeypatch, raised)
    assert error.kind == kind and error.retryable == (kind == "network")


def test_how_long_the_service_wants_to_be_left_alone_is_read(monkeypatch):
    error = failure(monkeypatch, Answer(429, {"error": {"message": "slow"}}, {"retry-after": "7"}))
    assert error.retry_after == 7


def test_keys_in_a_server_message_do_not_reach_the_screen(monkeypatch):
    key = "sk-proj-abcdefghij0123456789"
    error = failure(monkeypatch, Answer(400, {"error": {"message": f"bad header Bearer {key}"}}))
    assert key not in str(error)


# ── Trying again, and stopping ───────────────────────────────────────────────

def ask(service, notes=None, cancelled=lambda: False, text="hi"):
    agent = ChatAgent(None, cancelled, (notes if notes is not None else []).append)
    return asyncio.run(agent.ask(service, text, [])), agent


def test_a_busy_service_is_tried_again_and_the_user_is_told():
    service, notes = Service(ProviderError("Busy.", "server"), ProviderError("Slow.", "rate_limit", 0), "done"), []
    reply, agent = ask(service, notes)
    assert reply == "done" and service.calls == 3
    assert [note.split()[0] for note in notes] == ["Busy.", "Slow."] and all("again" in note for note in notes)
    assert [message["role"] for message in agent.messages] == ["user", "assistant"]


@pytest.mark.parametrize("kind", ["key", "model", "quota", "request", "timeout", "reply"])
def test_what_would_fail_again_is_not_tried_again(kind):
    service = Service(ProviderError("No.", kind), "never")
    with pytest.raises(ProviderError):
        ask(service)
    assert service.calls == 1


def test_it_gives_up_after_three_tries():
    service = Service(*[ProviderError("Down.", "server")] * 5)
    with pytest.raises(ProviderError):
        ask(service)
    assert service.calls == 3


def test_a_long_wait_is_reported_instead_of_sat_out():
    service = Service(ProviderError("Slow down.", "rate_limit", 120), "never")
    with pytest.raises(ProviderError, match="2 minutes"):
        ask(service)
    assert service.calls == 1


def test_stop_does_not_wait_for_the_service():
    release, stopped = threading.Event(), []

    class Silent(Service):
        def complete(self, system, messages, tools):
            release.wait(10)
            messages.append({"role": "assistant", "content": "late"})
            return base.Reply("late")

    agent = ChatAgent(None, lambda: bool(stopped))

    async def run():
        asking = asyncio.create_task(agent.ask(Silent(), "hi", []))
        await asyncio.sleep(0.05)
        stopped.append(True)
        started = time.monotonic()
        try:
            with pytest.raises(asyncio.CancelledError):
                await asking
            return time.monotonic() - started
        finally:
            release.set()

    assert asyncio.run(run()) < 1
    assert not agent.busy and agent.messages == []  # the late answer is thrown away


# ── Settings ─────────────────────────────────────────────────────────────────

def test_how_long_to_wait_for_a_reply_can_be_set(monkeypatch):
    seen = []
    monkeypatch.setattr(claude, "post_json", lambda url, body, headers=None, timeout=0: seen.append(timeout)
                        or {"stop_reason": "end_turn", "content": []})
    for value, expected in ((45, 45), (None, 600), ("soon", 600), (1, 10), (99999, 1800)):
        config = {"ai_provider": "claude", "anthropic_api_key": "k", "ai_timeout_seconds": value}
        build_provider(config).complete("s", [], [])
        assert seen[-1] == expected, value


@pytest.mark.parametrize("served, told", [("claude-opus-4-8", True), ("claude-opus-5-6", False),
                                          ("claude-opus-5-6-20261001", False), (None, False)])
def test_a_stand_in_model_is_named(monkeypatch, served, told):
    replies = [{"model": served, "stop_reason": "tool_use",
                "content": [{"type": "tool_use", "id": "a", "name": "lookup", "input": {}}]},
               {"model": served, "stop_reason": "end_turn", "content": [{"type": "text", "text": "done"}]}]
    monkeypatch.setattr(claude, "post_json", lambda *a, **k: replies.pop(0))
    notes = []

    async def run_tool(call):
        return "found", False

    agent = ChatAgent(run_tool, notify=notes.append)
    reply = asyncio.run(agent.ask(claude.Claude("k"), "hi", [{"name": "lookup"}]))
    assert reply == "done"
    assert len(notes) == (1 if told else 0)  # once for the request, not once for each step
    if told:
        assert served in notes[0] and "claude-opus-5-6" in notes[0]


@pytest.mark.parametrize("config, short, part", [
    ({}, "Gemini", "Gemini Live"),
    ({"voice_mode": "offline"}, "This PC", "nothing is sent"),
    ({"ai_provider": "claude"}, "Claude", "claude-opus-5-6"),
    ({"ai_provider": "openai", "openai_model": "m1"}, "OpenAI", "m1"),
    ({"ai_provider": "openai", "openai_model": "m1", "openai_url": "https://llm.example.com/v1"},
     "Own server", "llm.example.com"),
    ({"ai_provider": "openai", "openai_model": "m1", "openai_url": "http://localhost:8000"}, "Local server", "this PC"),
    ({"ai_provider": "ollama", "ollama_model": "llama3"}, "Ollama", "llama3"),
])
def test_who_answers_can_be_said_in_a_word(config, short, part):
    name, more = describe(config)
    assert name == short and part in more


# ── The connection check ─────────────────────────────────────────────────────

CLAUDE = {"ai_provider": "claude", "anthropic_api_key": "secret-key"}
OPENAI = {"ai_provider": "openai", "openai_api_key": "secret-key", "openai_model": "m1"}
OLLAMA = {"ai_provider": "ollama", "ollama_model": "llama3", "ollama_url": "http://server.example.com:11434"}
GEMINI = {"gemini_api_key": "secret-key"}
TAGS = Answer(200, {"models": [{"name": "llama3:latest"}]})


@pytest.mark.parametrize("config, pages, works, says", [
    (CLAUDE, {"/v1/models/claude-opus-5-6": Answer(200, {"id": "claude-opus-5-6"})}, True, "claude-opus-5-6"),
    (CLAUDE, {}, False, "model"),
    (CLAUDE, {"/v1/models/claude-opus-5-6": Answer(401, {"error": {"message": "no"}})}, False, "rejected"),
    (OPENAI, {"/v1/models": Answer(200, {"data": [{"id": "m1"}]})}, True, "m1"),
    (OPENAI, {"/v1/models": Answer(200, {"data": [{"id": "other"}]})}, False, "does not list"),
    (OLLAMA, {"/api/tags": TAGS, "/api/show": Answer(200, {"capabilities": ["completion", "tools"]})}, True, "llama3"),
    (OLLAMA, {"/api/tags": TAGS, "/api/show": Answer(200, {"capabilities": ["completion"]})}, False, "cannot use tools"),
    (OLLAMA, {"/api/tags": Answer(200, {"models": []})}, False, "ollama pull llama3"),
    (OLLAMA, {"/api/tags": requests.ConnectionError()}, False, "Could not reach"),
    (GEMINI, {"/v1beta/models": Answer(200, {"models": []})}, True, "accepted the key"),
    (GEMINI, {"/v1beta/models": Answer(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})},
     False, "rejected"),
])
def test_the_connection_check_says_what_is_wrong(monkeypatch, config, pages, works, says):
    asked = web(monkeypatch, pages)
    ok, words = health.check(config)
    assert (ok, says in words) == (works, True), words
    assert "secret-key" not in words and all("secret-key" not in url for url, _ in asked)


@pytest.mark.parametrize("config", [{}, {"ai_provider": "claude"}, {"ai_provider": "openai", "openai_model": "m"}])
def test_nothing_is_asked_without_a_key(monkeypatch, config):
    asked = web(monkeypatch, {})
    ok, words = health.check(config)
    assert not ok and "key" in words and not asked


# ── What the user sees ───────────────────────────────────────────────────────

def test_trouble_with_the_service_is_shown_and_goes_when_it_answers(monkeypatch):
    service = Service(*[ProviderError("No connection.", "network")] * 3, "hello")
    monkeypatch.setattr(bridge, "build_provider", lambda config: service)
    monkeypatch.setattr(bridge, "load_api_keys", lambda: {})
    monkeypatch.setattr(bridge, "load_memory", lambda: {})
    shown, log = [], []
    screen = SimpleNamespace(set_state=lambda *_: None, write_log=log.append, set_transcript=lambda *_: None,
                             set_provider_problem=shown.append)
    program = SimpleNamespace(ui=screen, _tool_declarations=lambda: [], _asst_name="Iris", _offline_active=False,
                              _tool_generation=0)
    link = bridge.ProviderBridge(program)
    monkeypatch.setattr(link, "_screen_picture", lambda: None)
    asyncio.run(link.handle("hi"))
    asyncio.run(link.handle("again"))
    assert shown == ["No connection.", ""]
    assert any("again" in line and line.startswith("SYS:") for line in log)
    assert log[-1] == "Iris: hello"


def test_the_outcome_of_an_allowed_action_is_not_taken_for_the_users_words(monkeypatch):
    """The user presses Allow while the request that asked is still running."""
    from core import untrusted
    from core.providers import history

    class Stepping(Service):
        def complete(self, system, messages, tools):
            reply = self.outcomes.pop(0)
            self.seen.append(messages[-1]["content"])
            messages.append({"role": "assistant", "content": reply.text})
            return reply

        def add_results(self, messages, results):
            self.results += [output for _, output, _ in results]
            messages.append({"role": "user", "content": "results"})

    steps = [base.ToolCall("1", "one", {}), base.ToolCall("2", "two", {})]
    service = Stepping(base.Reply("", steps), base.Reply("Both done."), base.Reply("It is deleted."))
    service.seen, service.results, ran = [], [], []
    monkeypatch.setattr(bridge, "build_provider", lambda config: service)
    monkeypatch.setattr(bridge, "load_api_keys", lambda: {})
    monkeypatch.setattr(bridge, "load_memory", lambda: {})
    screen = SimpleNamespace(set_state=lambda *_: None, write_log=lambda *_: None,
                             set_transcript=lambda *_: None, set_provider_problem=lambda *_: None)
    program = SimpleNamespace(ui=screen, _asst_name="Iris", _offline_active=False, _tool_generation=0,
                              _tool_declarations=lambda: [{"name": "one"}, {"name": "two"}])
    link = bridge.ProviderBridge(program)
    monkeypatch.setattr(link, "_screen_picture", lambda: None)
    note = untrusted.approved_action("Files: delete", "what the action printed")

    async def run_tool(call):
        ran.append(call.name)
        if call.name == "one":
            link.report(note)  # the Allow button
            await asyncio.sleep(0.02)
        return "ok", False

    async def request():
        program._loop = asyncio.get_running_loop()
        link.agent.run_tool = run_tool
        await link.handle("delete it, then open the folder")

    asyncio.run(request())
    assert ran == ["one", "two"] and service.results == ["ok", "ok"]  # nothing was skipped or redirected
    assert service.seen[-1] == note  # told afterwards, in a request of its own
    kept = history.HISTORY_FILE.read_text(encoding="utf-8")
    assert "Files: delete" in kept and "what the action printed" not in kept  # no tool results are kept


def test_the_header_names_who_answers_and_shows_trouble(window, monkeypatch):
    import ui as interface
    config = {"ai_provider": "claude", "anthropic_api_key": "k"}
    monkeypatch.setattr(interface, "_read_full_config", lambda: config)
    monkeypatch.setattr("core.providers.bridge.uses_other_provider", lambda: True)
    opened = []
    monkeypatch.setattr("widgets.ai_provider_dialog.open_ai_provider_dialog", lambda *a: opened.append(a))
    window._apply_mode("OFFLINE")
    assert window._provider_btn.text() == "Claude" and "claude-opus-5-6" in window._provider_btn.toolTip()
    window._provider_problem_sig.emit("No connection.")
    assert window._connection_lbl.isVisible() and window._connection_lbl.text() == "Not answering"
    assert window._connection_lbl.toolTip() == "No connection."
    window._apply_mode("OFFLINE")  # the same provider: the trouble is still there
    assert window._connection_lbl.isVisible()
    config["ai_provider"] = "openai"
    window._apply_mode("OFFLINE")  # another one starts clean
    assert not window._connection_lbl.isVisible() and window._provider_btn.text() == "OpenAI"
    window._provider_btn.click()
    assert len(opened) == 1


def test_the_dialog_can_try_the_connection_before_saving(app, monkeypatch, wait_for):
    from PyQt6.QtWidgets import QPushButton
    from widgets import ai_provider_dialog
    tried, saved = [], []
    monkeypatch.setattr(ai_provider_dialog, "load_api_keys", lambda: {"ai_provider": "claude",
                                                                      "anthropic_api_key": "stored-key"})
    monkeypatch.setattr(ai_provider_dialog, "save_ai_settings", saved.append)
    monkeypatch.setattr(health, "check", lambda config: tried.append(config) or (True, "Claude accepted the key."))
    dialog = ai_provider_dialog.ProviderDialog()
    try:
        dialog.fields["claude_model"].setText("claude-haiku-5-5")
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Test connection")
        button.click()
        assert wait_for(lambda: dialog.note.text() == "Claude accepted the key.")
        assert tried[0]["anthropic_api_key"] == "stored-key" and tried[0]["claude_model"] == "claude-haiku-5-5"
        assert button.isEnabled() and not saved
        monkeypatch.setattr(health, "check", lambda config: (False, "The key was rejected."))
        button.click()
        assert wait_for(lambda: dialog.error.text() == "The key was rejected.")
        assert not dialog.note.text()
    finally:
        dialog.deleteLater()


@pytest.mark.parametrize("url", ["https://evil.example/api.groq.com/v1", "https://api.groq.com.evil.example/v1",
                                 "http://api.groq.com/v1", "https://openrouter.ai@evil.example/v1"])
def test_an_environment_key_goes_only_to_its_own_host(monkeypatch, url):
    from core import llm_client
    sent = {}
    monkeypatch.setenv("GROQ_API_KEY", "example-groq")
    monkeypatch.setenv("OPENROUTER_API_KEY", "example-router")
    monkeypatch.setattr(llm_client.requests, "post", lambda url, **options: sent.update(options))
    llm_client._req_post(url, json={})
    assert "Authorization" not in sent.get("headers", {})
    llm_client._req_post("https://api.groq.com/openai/v1/chat/completions", json={})
    assert sent["headers"]["Authorization"] == "Bearer example-groq"
