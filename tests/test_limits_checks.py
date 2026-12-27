"""A set request limit is kept, fallbacks are tried in order, and results are checked honestly."""
import pytest

from core import llm_task
from core.agents import orchestrator
from core.providers import usage
from core.providers.base import ProviderError
from core.research import engine


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, "FILE", tmp_path / "usage.json")


def config(**extra):
    return {"ai_provider": "claude", "anthropic_api_key": "k", "openai_api_key": "k", **extra}


def test_the_daily_limit_stops_requests_before_they_are_sent(monkeypatch):
    sent = []
    monkeypatch.setattr(llm_task, "_once", lambda name, *a: sent.append(name) or "hi")
    usage.record("claude", {}), usage.record("claude", {})
    with pytest.raises(ProviderError) as caught:
        llm_task.ask("q", config=config(ai_daily_limit="2"))
    assert sent == [] and "2 requests" in str(caught.value) and usage.today()["claude"]["failures"] == 0
    assert llm_task.ask("q", config=config(ai_daily_limit="3")).text == "hi"
    assert llm_task.ask("q", config=config(ai_daily_limit="")).text == "hi"
    assert llm_task.ask("q", config=config(ai_daily_limit="lots")).text == "hi", "not a number means no limit"


def test_fallbacks_are_tried_in_the_order_written(monkeypatch):
    tried = []

    def once(name, *a):
        tried.append(name)
        if name != "ollama":
            raise ProviderError("down", "network")
        return "from the third"

    monkeypatch.setattr(llm_task, "_once", once)
    monkeypatch.setattr(llm_task, "BACKOFF", (0.0, 0.0))
    answer = llm_task.ask("q", config=config(ai_fallback_provider="openai, ollama", ollama_url="http://10.0.0.2:11434"))
    assert answer.text == "from the third" and "did not answer" in answer.by
    assert [n for i, n in enumerate(tried) if i == 0 or tried[i - 1] != n] == ["claude", "openai", "ollama"]


def test_reply_time_is_recorded(monkeypatch):
    monkeypatch.setattr(llm_task, "_once", lambda *a: "hi")
    llm_task.ask("q", config=config())
    assert usage.today()["claude"]["timed"] == 1 and "seconds" in usage.describe()


def test_a_row_written_before_timing_existed_still_counts(tmp_path):
    from datetime import date

    from core import safe_store
    safe_store.write_json(usage.FILE, {"days": {date.today().isoformat(): {"claude": {
        "requests": 1, "failures": 0, "input": 0, "output": 0, "uncounted": 0}}}})
    usage.timed("claude", 2.0)
    assert usage.today()["claude"] == {"requests": 1, "failures": 0, "input": 0, "output": 0, "uncounted": 0,
                                       "timed": 1, "ms": 2000}


def source(number, site, text):
    from core.research.fetch import Page
    return engine.Source(number, Page(f"https://{site}/p", "t", text, ""), "medium", [])


def test_a_disagreement_needs_quotes_from_two_sites():
    sources = [source(1, "one.org", "The bridge opened in the spring of 1932 after works."),
               source(2, "two.org", "Records show the bridge opened in late autumn 1933 instead.")]
    reply = {"disagreements": [
        {"point": "When it opened", "positions": [{"source": 1, "quote": "the bridge opened in the spring of 1932"},
                                                  {"source": 2, "quote": "the bridge opened in late autumn 1933"}]},
        {"point": "Made up", "positions": [{"source": 1, "quote": "the bridge opened in the spring of 1932"},
                                           {"source": 2, "quote": "words that are not in that page at all"}]}]}
    [only] = engine.check_disagreements(reply, sources)
    assert only["point"] == "When it opened" and [n for n, _ in only["positions"]] == [1, 2]
    text = engine.report("q", reply, [], sources, [])
    assert "Sources disagree" in text and "Made up" not in text


def test_the_result_is_checked_against_the_goal_and_labelled_as_judgement(monkeypatch):
    monkeypatch.setattr(llm_task, "ask_json", lambda *a, **k: ({"met": "partly", "missing": "the prices"}, "Claude"))
    said = orchestrator.goal_check("compare prices", "A report.", lambda: False)
    assert "partly" in said and "the prices" in said and "judgement" in said
    monkeypatch.setattr(llm_task, "ask_json", lambda *a, **k: ({"met": "certainly!"}, "Claude"))
    assert orchestrator.goal_check("g", "r", lambda: False) == ""

    def fails(*a, **k):
        raise ProviderError("no")
    monkeypatch.setattr(llm_task, "ask_json", fails)
    assert orchestrator.goal_check("g", "r", lambda: False) == ""
