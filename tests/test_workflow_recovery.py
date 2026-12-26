"""Pause, retry, recovery after a stop or crash, and what agents may do with connected accounts."""
import threading
import time

import pytest

from actions import background_tasks
from actions import services as tool
from core import confirm, jobs, legacy_policy
from core.agents import checkpoint, orchestrator, registry
from core.integrations import manager
from core.untrusted import Failed
from tests import connector_replies, fake_services
from tests.fake_services import Response


def step(number, tool_name="web_search", agent="research", **parameters):
    return {"id": f"s{number}", "agent": agent, "tool": tool_name, "parameters": parameters or {"query": f"q{number}"}}


@pytest.fixture
def pool(monkeypatch):
    made = jobs.JobManager()
    monkeypatch.setattr(jobs, "_manager", made)
    monkeypatch.setattr(orchestrator, "_RETRY_WAITS", (0, 0))
    return made


@pytest.fixture
def tools(monkeypatch):
    """Each call is noted; answers[tool query or action] may be a list given in turn."""
    calls, answers = [], {}

    def run(name, parameters):
        key = parameters.get("query") or parameters.get("action")
        calls.append(key)
        found = answers.get(key, f"result of {key}")
        if isinstance(found, list):
            found = found.pop(0) if len(found) > 1 else found[0]
        return found() if callable(found) else found

    monkeypatch.setattr(orchestrator, "_tool_runner", run)
    return calls, answers


def run(pool, steps, run_id=None):
    return pool.start("agents", "goal",
                      lambda j: orchestrator.execute(j, "goal", orchestrator.restored(steps), run_id))


def finished(job):
    assert job.ended.wait(10)
    return job


def transient(text="down"):
    found = Failed(text)
    found.code = "unavailable"
    return found


def test_pausing_holds_the_next_step_until_resumed(pool, tools):
    calls, answers = tools
    reached, go = threading.Event(), threading.Event()
    answers["q1"] = lambda: (reached.set(), go.wait(5), "one")[2]
    job = run(pool, [step(1), step(2)])
    assert reached.wait(5) and pool.pause(job.id)
    go.set()
    for _ in range(100):
        if job.state == "paused":
            break
        time.sleep(0.02)
    time.sleep(0.2)
    assert job.state == "paused" and calls == ["q1"] and job in pool.running()
    assert pool.resume(job.id)
    assert finished(job).state == "done" and calls == ["q1", "q2"]


def test_a_paused_task_can_be_cancelled(pool, tools):
    calls, answers = tools
    reached, go = threading.Event(), threading.Event()
    answers["q1"] = lambda: (reached.set(), go.wait(5), "one")[2]
    job = run(pool, [step(1), step(2)])
    assert reached.wait(5) and pool.pause(job.id)
    go.set()
    assert pool.cancel(job.id) and finished(job).state == "cancelled" and calls == ["q1"]


def test_a_reading_step_is_tried_again_when_the_trouble_is_passing(pool, tools):
    calls, answers = tools
    answers["q1"] = [transient(), transient(), "there"]
    job = finished(run(pool, [step(1)]))
    assert job.state == "done" and calls == ["q1", "q1", "q1"]
    assert any("again" in text for _, text in job.steps)


@pytest.mark.parametrize("answer", [Failed("not allowed"), "Unknown action: x"])
def test_a_lasting_failure_is_not_tried_again(pool, tools, answer):
    calls, answers = tools
    answers["q1"] = answer
    assert finished(run(pool, [step(1)])).state == "failed" and calls == ["q1"]


def test_a_changing_step_is_never_tried_again_by_itself(pool, tools):
    calls, answers = tools
    answers["create_folder"] = transient()
    finished(run(pool, [step(1, "file_controller", "files", action="create_folder", name="x")]))
    assert calls == ["create_folder"]


def test_an_unfinished_run_is_kept_and_only_the_rest_is_done_again(pool, tools):
    calls, answers = tools
    answers["q2"] = [Failed("no"), "two"]
    job = finished(run(pool, [step(1), step(2), {**step(3), "parameters": {"query": "{{s1}} {{s2}}"}}]))
    assert checkpoint.unfinished()[0]["id"] == job.id
    again = finished(run(pool, checkpoint.restore(job.id), job.id))
    assert again.state == "done" and calls == ["q1", "q2", "q2", "result of q1 two"]
    assert checkpoint.unfinished() == []


def test_a_finished_run_leaves_nothing_behind(pool, tools):
    finished(run(pool, [step(1)]))
    assert checkpoint.unfinished() == [] and checkpoint.load("anything") is None


def test_a_change_cut_off_by_a_crash_is_not_done_twice(pool, tools):
    calls, _ = tools
    steps = orchestrator.parse([step(1, "file_controller", "files", action="move", path="a", destination="b"),
                                step(2), step(3, "approval", "planning", message="go?")])
    steps[0].status, steps[1].status, steps[2].status = "running", "running", "done"
    checkpoint.save("abc", "goal", steps)
    restored = {s["id"]: s for s in checkpoint.restore("abc")}
    assert restored["s1"]["status"] == "failed" and restored["s1"]["error"]["code"] == "unknown_outcome"
    assert restored["s2"]["status"] == "waiting"
    assert restored["s3"]["status"] == "waiting"  # an old yes is asked for again


def test_saved_runs_are_encrypted_and_expire(monkeypatch):
    monkeypatch.setattr(checkpoint.secret_store, "protect", lambda v: "hidden:" + v[::-1])
    monkeypatch.setattr(checkpoint.secret_store, "reveal", lambda v: v[len("hidden:"):][::-1])
    steps = orchestrator.parse([step(1)])
    steps[0].output = "private text"
    checkpoint.save("abc", "private goal", steps)
    assert "private" not in checkpoint.FILE.read_text(encoding="utf-8")
    assert checkpoint.load("abc")["goal"] == "private goal"
    monkeypatch.setattr(checkpoint, "_now", lambda: time.time() + checkpoint.KEEP_SECONDS + 1)
    assert checkpoint.unfinished() == []


def test_the_task_tool_pauses_resumes_and_retries(pool, tools):
    calls, answers = tools
    answers["q1"] = [Failed("no"), "one"]
    job = finished(run(pool, [step(1)]))
    assert job.id in background_tasks.handle({"action": "unfinished"})
    said = background_tasks.handle({"action": "retry", "task": job.id})
    assert "Started" in said
    assert finished(pool.get(said.split("task ")[1].split(":")[0])).state == "done"
    assert "No running task" in background_tasks.handle({"action": "pause", "task": "nope"})
    assert "nothing" in background_tasks.handle({"action": "retry", "task": job.id}).lower()


def test_agents_may_use_the_services_that_fit_their_job():
    def may(agent, service, action):
        return registry.may(agent, "services", {"service": service, "action": action})
    assert may("email", "gmail", "search") and may("calendar", "outlook_calendar", "create")
    assert may("coding", "github", "issues") and may("files", "google_drive", "search")
    assert may("messaging", "slack", "history") and may("messaging", "notion", "create_page")
    assert not may("email", "github", "create_issue") and not may("research", "gmail", "send")
    for service in manager.services().values():  # every capability belongs to some agent
        for name in service.capabilities:
            assert any(may(agent, service.id, name) for agent in registry.AGENTS), f"{service.id}.{name}"


def test_reading_is_told_apart_from_changing():
    assert registry.read_only("services", {"service": "gmail", "action": "search"})
    assert not registry.read_only("services", {"service": "gmail", "action": "send"})
    assert not registry.read_only("services", {"service": "nope", "action": "x"})
    assert registry.read_only("web_search", {}) and not registry.read_only("computer_settings", {})


def test_an_earlier_result_cannot_choose_a_recipient_or_item():
    steps = orchestrator.parse([step(1), step(2, "services", "email", service="gmail", action="send",
                                             to="{{s1}}", body="{{s1}}")])
    assert orchestrator.review(steps) == ["s2: an earlier result may not decide “to”"]


def test_a_workflow_reads_mail_and_asks_before_sending(pool, monkeypatch):
    fake_services.connect("google")
    fake = connector_replies.stand_in(fake_services.install(monkeypatch))
    fake.on("GET", "/users/me/messages", Response(503, {}), Response(503, {}), Response(503, {}),
            {"messages": [{"id": "m1"}]})
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, p: legacy_policy.guarded_call(
        name, p, lambda: tool.handle(p)))
    screen = fake_services.Screen()
    try:
        job = run(pool, [step(1, "services", "email", service="gmail", action="search", query="recruiter"),
                         step(2, "services", "email", service="gmail", action="send", to="dana@example.com",
                              subject="Re: roles", body="About: {{s1}}")])
        for _ in range(200):
            if screen.shown:
                break
            time.sleep(0.02)
        title, detail = screen.shown[0]
        assert job.state == "waiting" and "Interview" in detail and not fake.changes()
        confirm.resolve(False)
        finished(job)
        assert not fake.changes() and [s["status"] for s in job.data["steps"]] == ["done", "declined"]
    finally:
        screen.restore()
