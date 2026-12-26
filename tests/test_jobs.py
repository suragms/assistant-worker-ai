"""Foundations of Phase 3: asking the chosen AI, background jobs and waiting for an answer."""
import threading
import time

import pytest

from core import approvals, confirm, jobs, llm_task
from core.providers.base import ProviderError, Reply


class Fake:
    """A provider that answers from a list; an exception in the list is raised."""

    def __init__(self, *replies):
        self.replies, self.asked, self.model = list(replies), [], "fake-model"

    def user_message(self, text, image):
        return {"role": "user", "content": text, "image": image}

    def complete(self, system, messages, tools):
        self.asked.append((system, messages[0]["content"], tools))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return Reply(reply)


@pytest.fixture
def chosen(monkeypatch):
    """Claude is the chosen provider and `fake` answers for it."""
    def use(*replies):
        fake = Fake(*replies)
        monkeypatch.setattr(llm_task, "build_provider", lambda config: fake)
        monkeypatch.setattr(llm_task, "BACKOFF", (0.0, 0.0))
        return fake, {"ai_provider": "claude", "anthropic_api_key": "x"}
    return use


def test_the_chosen_provider_answers_and_is_named(chosen):
    fake, config = chosen("  Paris.  ")
    answer = llm_task.ask("Capital of France?", system="Be short.", config=config)
    assert (answer.text, answer.by) == ("Paris.", "Claude")
    system, prompt, tools = fake.asked[0]
    assert "OUTSIDE DATA" in system and "Be short." in system
    assert prompt == "Capital of France?" and tools == []


def test_offline_voice_mode_asks_no_service(monkeypatch):
    from core import gemini
    monkeypatch.setattr(gemini, "call", lambda *a, **k: pytest.fail("Gemini was asked"))
    with pytest.raises(ProviderError) as said:
        llm_task.ask("hello", config={"gemini_api_key": "k", "voice_mode": "offline"})
    assert said.value.kind == "setup"


def test_gemini_is_asked_with_the_saved_key(monkeypatch):
    from core import gemini
    seen = {}

    def call(contents, tier, timeout_ms, key):
        seen.update(contents=contents, key=key)
        return type("R", (), {"text": "hi"})()

    monkeypatch.setattr(gemini, "call", call)
    assert llm_task.ask("hello", config={"gemini_api_key": "k"}).text == "hi"
    assert seen["key"] == "k" and seen["contents"][0].endswith("hello")
    monkeypatch.setattr(gemini, "call", lambda *a, **k: None)
    monkeypatch.setattr(llm_task, "BACKOFF", (0.0, 0.0))
    with pytest.raises(ProviderError):
        llm_task.ask("hello", config={"gemini_api_key": "k"})
    with pytest.raises(ProviderError):
        llm_task.ask("hello", config={})


def test_a_busy_service_is_tried_again_and_a_refused_key_is_not(chosen):
    fake, config = chosen(ProviderError("busy", "rate_limit"), ProviderError("down", "server"), "ok")
    assert llm_task.ask("q", config=config).text == "ok" and len(fake.asked) == 3
    fake, config = chosen(ProviderError("bad key", "key"), "never")
    with pytest.raises(ProviderError):
        llm_task.ask("q", config=config)
    assert len(fake.asked) == 1


def test_stop_is_heard_while_an_answer_is_awaited(monkeypatch):
    release = threading.Event()

    class Slow(Fake):
        def complete(self, system, messages, tools):
            release.wait(5)
            return Reply("late")

    monkeypatch.setattr(llm_task, "build_provider", lambda config: Slow())
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    started = time.monotonic()
    with pytest.raises(llm_task.Cancelled):
        llm_task.ask("q", config={"ai_provider": "claude"}, cancelled=stop.is_set)
    assert time.monotonic() - started < 2
    release.set()


def test_json_is_read_out_of_a_wordy_answer():
    assert llm_task.parse_json('Sure:\n```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]}
    assert llm_task.parse_json("see {not json} then [3]") == [3]
    with pytest.raises(ProviderError):
        llm_task.parse_json("no data here")


@pytest.mark.parametrize("module, name", [("openai_compat", "OpenAI"), ("openai_compat", "Ollama"),
                                          ("claude", "Claude")])
def test_a_question_without_tools_sends_no_tool_list(monkeypatch, module, name):
    import importlib
    providers = importlib.import_module(f"core.providers.{module}")
    bodies = []

    def post_json(url, body, headers=None, timeout=0):
        bodies.append(body)
        return {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "message": {"content": "ok"}, "stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr(providers, "post_json", post_json)
    provider = {"OpenAI": lambda: providers.OpenAI("k", "m"), "Ollama": lambda: providers.Ollama("m"),
                "Claude": lambda: providers.Claude("k")}[name]()
    assert provider.complete("s", [provider.user_message("hi", None)], []).text == "ok"
    assert "tools" not in bodies[0]


# ── jobs ─────────────────────────────────────────────────────────────────────

def finish(job):
    assert job.ended.wait(5), "the job did not end"
    return job


def test_a_job_reports_its_steps_and_result(tmp_path):
    manager, events = jobs.JobManager(tmp_path / "jobs.json"), []
    manager.subscribe(lambda job, event: events.append(event))

    def work(job):
        job.progress("first   step")
        job.data["n"] = 1
        return "All of it."

    job = finish(manager.start("test", "A  title", work))
    assert (job.state, job.result, job.title) == ("done", "All of it.", "A title")
    assert [text for _, text in job.steps] == ["first step"]
    assert events == ["started", "progress", "finished"]
    [saved] = manager.history()
    assert saved["title"] == "A title" and saved["state"] == "done"
    assert "All of it." not in (tmp_path / "jobs.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("raised, code", [
    (jobs.JobError("no folder", "not_found"), "not_found"),
    (ProviderError("bad key", "key"), "provider_key"),
    (ValueError("secret detail"), "error"),
])
def test_a_failed_job_says_why_in_a_structured_way(raised, code):
    def work(job):
        raise raised

    job = finish(jobs.JobManager().start("test", "t", work))
    assert job.state == "failed" and job.error["code"] == code
    assert "secret detail" not in job.error["message"]


def test_a_job_is_cancelled_at_once_and_cannot_go_on(tmp_path):
    manager, going = jobs.JobManager(), threading.Event()

    def work(job):
        going.set()
        while True:
            time.sleep(.02)
            job.progress("working")

    job = manager.start("test", "t", work)
    assert going.wait(2) and manager.cancel(job.id)
    assert finish(job).state == "cancelled"
    assert not manager.cancel(job.id) and manager.cancel_all() == 0


def test_a_result_after_a_stop_is_not_reported_as_done():
    manager, stop_seen = jobs.JobManager(), threading.Event()

    def work(job):
        stop_seen.wait(2)
        return "finished anyway"

    job = manager.start("test", "t", work)
    manager.cancel(job.id)
    stop_seen.set()
    assert finish(job).state == "cancelled"


def test_only_so_many_jobs_run_at_once():
    manager, release = jobs.JobManager(max_running=1), threading.Event()
    first = manager.start("test", "one", lambda job: release.wait(5) and "")
    with pytest.raises(jobs.JobError) as said:
        manager.start("test", "two", lambda job: "")
    assert said.value.code == "busy"
    release.set()
    finish(first)
    finish(manager.start("test", "two", lambda job: ""))
    assert "two: done" in manager.describe()


# ── waiting for the user ─────────────────────────────────────────────────────

@pytest.fixture
def screen():
    """The interface stand-in: what was asked, and a way to answer it."""
    before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
    shown, told = [], []
    confirm.bind(lambda title, detail: shown.append((title, detail)), lambda: None, done=lambda *a: told.append(a))
    confirm._pending = None
    yield shown, told
    confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = before


def waiting_for_answer(**options):
    outcome = []
    thread = threading.Thread(target=lambda: outcome.append(approvals.ask_and_wait("Run it", "detail", **options)))
    thread.start()
    return thread, outcome


def shown_within(shown, count=1, seconds=2.0):
    end = time.monotonic() + seconds
    while len(shown) < count and time.monotonic() < end:
        time.sleep(.01)
    return len(shown) >= count


@pytest.mark.parametrize("answer", [True, False])
def test_the_work_waits_for_the_button(screen, answer):
    shown, told = screen
    thread, outcome = waiting_for_answer()
    assert shown_within(shown) and thread.is_alive()
    assert shown[0] == ("Run it", "detail")
    confirm.resolve(answer)
    thread.join(3)
    assert outcome == [answer]
    time.sleep(.1)
    assert told == []  # the asker takes the answer; the model is not told "allowed"


def test_no_answer_is_no_and_the_question_leaves(screen):
    shown, _ = screen
    thread, outcome = waiting_for_answer(timeout=0.3)
    thread.join(3)
    assert outcome == [False] and confirm.pending_title() == ""


def test_stopping_the_work_withdraws_its_question(screen):
    shown, _ = screen
    stop = threading.Event()
    thread, outcome = waiting_for_answer(cancelled=stop.is_set)
    assert shown_within(shown)
    stop.set()
    thread.join(3)
    assert outcome == [False] and confirm.pending_title() == ""


def test_it_waits_its_turn_behind_another_question(screen):
    shown, _ = screen
    confirm.request("other", "Other", "x", lambda: "done")
    thread, outcome = waiting_for_answer()
    time.sleep(.3)
    assert len(shown) == 1
    confirm.resolve(False)
    assert shown_within(shown, 2)
    confirm.resolve(True)
    thread.join(3)
    assert outcome == [True]


def test_with_nothing_to_ask_with_the_answer_is_no():
    before = confirm._show_cb
    confirm._show_cb = None
    try:
        assert approvals.ask_and_wait("Run it", "d", timeout=1) is False
    finally:
        confirm._show_cb = before
