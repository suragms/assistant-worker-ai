"""Who is asked when the chosen AI fails, what each can take, and what it cost in tokens."""
from pathlib import Path

import pytest

from actions import file_processor
from core import llm_task
from core.providers import openai_compat, usage
from core.providers.base import ProviderError
from memory import config_manager

CONFIG = {"ai_provider": "openai", "openai_api_key": "k", "openai_model": "m",
          "claude_model": "", "anthropic_api_key": "k2"}


def answers(monkeypatch, **by_provider):
    asked = []

    def once(name, config, system, prompt, image):
        asked.append(name)
        answer = by_provider[name]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(llm_task, "_once", once)
    monkeypatch.setattr(llm_task, "_pause", lambda *a: None)
    return asked


def test_no_other_company_is_asked_unless_the_user_chose_one(monkeypatch):
    asked = answers(monkeypatch, openai=ProviderError("down", "server"), claude="hi")
    with pytest.raises(ProviderError, match="down"):
        llm_task.ask("q", config=CONFIG)
    assert set(asked) == {"openai"}


@pytest.mark.parametrize("kind", ["server", "network", "timeout", "rate_limit", "quota"])
def test_the_chosen_second_provider_steps_in_and_is_named(monkeypatch, kind):
    answers(monkeypatch, openai=ProviderError("down", kind), claude="hi")
    answer = llm_task.ask("q", config={**CONFIG, "ai_fallback_provider": "claude"})
    assert answer.text == "hi" and answer.by.startswith("Claude") and "did not answer" in answer.by


@pytest.mark.parametrize("kind", ["key", "request", "reply", "setup"])
def test_a_mistake_is_not_sent_elsewhere(monkeypatch, kind):
    asked = answers(monkeypatch, openai=ProviderError("bad", kind), claude="hi")
    with pytest.raises(ProviderError, match="bad"):
        llm_task.ask("q", config={**CONFIG, "ai_fallback_provider": "claude"})
    assert "claude" not in asked


def test_both_failing_reports_the_first(monkeypatch):
    answers(monkeypatch, openai=ProviderError("first", "server"), claude=ProviderError("second", "server"))
    with pytest.raises(ProviderError, match="first"):
        llm_task.ask("q", config={**CONFIG, "ai_fallback_provider": "claude"})


@pytest.mark.parametrize("listed, sees", [(["completion"], False), (["completion", "vision"], True), (None, True)])
def test_a_picture_is_not_sent_to_a_model_that_says_it_cannot_see(monkeypatch, listed, sees):
    monkeypatch.setattr(openai_compat, "post_json",
                        lambda *a, **k: {} if listed is None else {"capabilities": listed})
    model = openai_compat.Ollama("llama", "http://localhost:11434")
    if sees:
        assert model.user_message("look", b"jpeg")["images"]
    else:
        with pytest.raises(ProviderError, match="cannot look at pictures"):
            model.user_message("look", b"jpeg")
    assert "images" not in model.user_message("no picture", None)


def test_tokens_are_added_up_only_where_the_service_says(monkeypatch):
    usage.record("openai", {"prompt_tokens": 10, "completion_tokens": 3})
    usage.record("claude", {"input_tokens": 5, "output_tokens": 2})
    usage.record("ollama", {"prompt_eval_count": 7, "eval_count": 1})
    usage.record("openai", None)
    usage.failed("openai")
    today = usage.today()
    assert today["openai"] == {"requests": 2, "failures": 1, "input": 10, "output": 3, "uncounted": 1}
    assert today["claude"]["input"] == 5 and today["ollama"]["output"] == 1
    usage.clear()
    assert usage.today() == {}


def test_a_reply_records_its_tokens(monkeypatch):
    monkeypatch.setattr(openai_compat, "post_json", lambda *a, **k: {
        "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 1}})
    openai_compat.OpenAI("k", "m").complete("s", [], [])
    assert usage.today()["openai"]["input"] == 4


def test_a_video_is_summarised_from_its_speech(monkeypatch, tmp_path):
    done = []
    monkeypatch.setattr(file_processor.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(file_processor, "_process_audio",
                        lambda path, action, params, speak=None: done.append(action) or "summary")
    video = tmp_path / "meeting.mp4"
    video.write_bytes(b"0")
    assert file_processor._process_video(video, "summarize", {}) == "summary" and done == ["summarize"]


@pytest.mark.parametrize("stored, used", [(None, 0.5), (0.7, 0.7), (5, 0.9), (0, 0.2), ("loud", 0.5)])
def test_wake_sensitivity_stays_in_range(monkeypatch, stored, used):
    monkeypatch.setattr(config_manager, "load_api_keys",
                        lambda: {} if stored is None else {"wake_threshold": stored})
    assert config_manager.get_wake_threshold() == used
