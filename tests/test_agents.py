"""Specialist agents: each held to its own tools, every step through the gate, results reported as they are.

The planner's replies are stand-ins; the gate and the tools are the app's own.
"""
import json
import time

import pytest

from actions import agent_team, calendar_events, email_draft
from core import calendar, confirm, jobs, legacy_policy, llm_task
from core.action_loader import discover_actions
from core.agents import orchestrator, registry
from core.paths import resource_path

ACTIONS = discover_actions(actions_dir=resource_path("actions"), lazy=True)


@pytest.fixture(autouse=True)
def real_tools(monkeypatch):
    # The app keeps one runtime; a Stop pressed by an earlier test must not carry over.
    monkeypatch.setattr("core.agent_runtime._runtime", None)
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: ACTIONS.run(name, args))


@pytest.fixture
def screen():
    before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
    shown, told = [], []
    confirm.bind(lambda title, detail: shown.append((title, detail)), lambda: None, done=lambda *a: told.append(a))
    confirm._pending = None
    yield shown, told
    confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = before


def step(agent, tool, needs=(), **parameters):
    return {"agent": agent, "tool": tool, "parameters": parameters, "needs": list(needs), "purpose": tool}


def start(goal, steps, manager=None):
    manager = manager or jobs.JobManager()
    return manager.start("agents", goal, lambda job: orchestrator.execute(job, goal, orchestrator.parse(steps))), manager


def done(job):
    assert job.ended.wait(30), job.steps
    return job


def wait_until(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(.01)
    return condition()


def test_every_agents_tools_exist():
    inline = {"write", "recall", "system_status", "approval", "briefing", "organize_downloads"}
    for agent in registry.AGENTS.values():
        for tool, operations in agent.tools.items():
            assert tool in ACTIONS.names() | inline, f"{agent.name}: {tool}"
            if tool in ACTIONS.names() and operations:
                declared = next(d for d in ACTIONS.get_tool_declarations() if d["name"] == tool)["parameters"]["properties"]
                offered = set(declared.get("action", {}).get("enum", operations))
                assert operations <= offered, f"{agent.name}: {tool} {operations - offered}"
    assert registry.AGENTS["security"].tools == {}


@pytest.mark.parametrize("bad, said", [
    (step("files", "send_message", receiver="x"), "may not use send_message"),
    (step("files", "file_controller", action="delete", path="x"), "may not use file_controller delete"),
    (step("research", "coding", action="task"), "may not use coding task"),
    (step("nobody", "write"), "nobody agent"),
    (step("files", "file_controller", action="read", path="{{s1}}"), "may not decide “path”"),
    (step("planning", "write", instruction="{{s2}}"), "before it has run"),
    (step("desktop", "computer_settings", description="{{s1}}"), "may not decide"),
    (step("coding", "coding", action="task", text="{{s1}}"), "may not decide"),
    (step("files", "file_controller", needs=["s5"], action="list"), "does not come before"),
])
def test_a_plan_outside_the_rules_does_not_run_at_all(bad, said):
    job, _ = start("goal", [step("calendar", "planner", action="add_note", text="first"), bad])
    done(job)
    assert job.state == "failed" and job.error["code"] == "not_allowed" and said in job.error["message"]


def test_results_flow_into_text_only_and_failures_are_structured(tmp_path, monkeypatch):
    (tmp_path / "report.txt").write_text("Sales rose by a tenth.")
    monkeypatch.setattr("actions.file_controller._is_safe_path", lambda path: True, raising=False)
    prompts = []

    def ask(prompt, **options):
        prompts.append(prompt)
        return llm_task.Answer("Summary: sales rose.", "Claude")

    monkeypatch.setattr(llm_task, "ask", ask)
    job, _ = start("tell me about the report", [
        step("files", "documents", action="add", file=str(tmp_path / "report.txt")),
        step("data", "documents", action="read", file=str(tmp_path / "report.txt")),
        step("planning", "write", needs=["s2"], instruction="Summarise {{s2}}"),
        step("files", "documents", action="add", file=str(tmp_path / "missing.txt")),
    ])
    done(job)
    assert job.state == "done", job.error
    assert [s["status"] for s in job.data["steps"]] == ["done", "done", "done", "failed"]
    assert "no file" in job.data["steps"][3]["error"]["message"]
    assert "Sales rose by a tenth." in prompts[0] and "OUTSIDE DATA" in prompts[0]
    assert "Summary: sales rose." in job.data["report"]


def test_one_failure_skips_what_needed_it_and_keeps_the_rest(monkeypatch):
    def tools(name, args):
        if args.get("action") == "find":
            return "Tool 'file_controller' failed: disk error"
        return "fine"

    monkeypatch.setattr(orchestrator, "_tool_runner", tools)
    job, _ = start("g", [step("files", "file_controller", action="find", name="x"),
                         step("planning", "planner", needs=["s1"], action="add_note", text="{{s1}}"),
                         step("files", "file_controller", action="list")])
    done(job)
    steps = job.data["steps"]
    assert [s["status"] for s in steps] == ["failed", "skipped", "done"]
    assert steps[0]["error"]["code"] == "tool_error" and steps[1]["error"]["code"] == "earlier_step"
    assert "1 of 3" in job.result and "Not done" in job.result


@pytest.mark.parametrize("answer, status", [(True, "done"), (False, "declined")])
def test_a_step_that_asks_waits_for_the_button(screen, monkeypatch, answer, status):
    shown, told = screen
    ran = []
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: legacy_policy.guarded_call(
        name, args, lambda: ran.append(name) or "Opened the settings."))
    job, _ = start("g", [step("desktop", "computer_settings", action="type_text", value="hello"),
                         step("calendar", "planner", action="add_note", text="x")])
    assert wait_until(lambda: shown and job.state == "waiting")
    assert ran == []
    monkeypatch.setattr("core.window_focus.restore", lambda window: True)
    confirm.resolve(answer)
    done(job)
    assert job.data["steps"][0]["status"] == status, job.data["steps"][0]["error"]
    assert ("computer_settings" in ran) is answer
    assert told == []  # the agents report it themselves


def test_what_the_app_refuses_is_not_counted_as_done(monkeypatch):
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: legacy_policy.guarded_call(
        "desktop_control", {"action": "task"}, lambda: "ran"))
    job, _ = start("g", [step("files", "file_controller", action="list")])
    assert done(job).state == "failed" and "disabled" in job.data["steps"][0]["error"]["message"]


def test_an_allowed_action_may_take_longer_than_the_wait_for_an_answer(screen, monkeypatch):
    monkeypatch.setattr(orchestrator, "ANSWER_SECONDS", 0.3)
    monkeypatch.setattr(orchestrator, "_tool_runner",
                        lambda name, args: confirm.request("k", "Slow", "d", lambda: time.sleep(.8) or "slow result"))
    job, _ = start("g", [step("files", "file_controller", action="list")])
    assert wait_until(lambda: confirm.pending_title())
    confirm.resolve(True)
    assert done(job).state == "done" and job.data["steps"][0]["output"] == "slow result"


def test_cancelling_takes_the_question_off_the_screen(screen, monkeypatch):
    shown, _ = screen
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: confirm.request("k", "Do it", "d", lambda: "x"))
    job, manager = start("g", [step("files", "file_controller", action="list")])
    assert wait_until(lambda: confirm.pending_title())
    assert manager.cancel(job.id)
    done(job)
    assert job.state == "cancelled" and confirm.pending_title() == ""


def test_the_planner_is_asked_and_its_refusal_is_passed_on(monkeypatch):
    replies = [{"steps": [], "reason": "I cannot send post."}, {"steps": [step("calendar", "planner", action="list")]}]
    monkeypatch.setattr(llm_task, "ask", lambda prompt, **o: llm_task.Answer(json.dumps(replies.pop(0)), "Claude"))
    with pytest.raises(jobs.JobError, match="cannot send post"):
        orchestrator.make_plan("post a letter")
    steps, by = orchestrator.make_plan("list tasks")
    assert [s.tool for s in steps] == ["planner"] and by == "Claude" and orchestrator.review(steps) == []


def test_a_draft_is_saved_and_opened_but_never_sent(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("core.documents.export.folder", lambda: tmp_path)
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    said = email_draft.handle({"action": "draft", "to": "a@example.com", "subject": "Hi\nBcc: x@y.com",
                               "body": "Line one & two"})
    assert "not sent" in said
    assert opened[0].startswith("mailto:a@example.com?subject=Hi%20Bcc") and "%26%20two" in opened[0]
    [draft] = tmp_path.glob("*.eml")
    read = email_draft.handle({"action": "read", "file": str(draft)})
    assert "Line one & two" in read and "To: a@example.com" in read and "\nBcc:" not in read
    assert "Not an email address" in email_draft.handle({"to": "bob", "body": "x"})
    assert "Not an email address" in email_draft.handle({"to": "a@b.com?bcc=c@d.com", "body": "x"})


def test_events_are_kept_and_travel_as_ics(tmp_path, monkeypatch):
    monkeypatch.setattr("core.documents.export.folder", lambda: tmp_path)
    assert "Added" in calendar_events.handle({"action": "add", "title": "Demo, with; marks",
                                              "start": "2099-03-09 14:30", "location": "Room 1"})
    calendar.add("Holiday", "2099-03-10")
    assert "Saved 2 events" in calendar_events.handle({"action": "export"})
    [file] = tmp_path.glob("*.ics")
    calendar.FILE.unlink()
    assert calendar.import_ics(file) == (2, 0) and calendar.import_ics(file) == (2, 0)
    assert [(e["title"], e["all_day"]) for e in calendar.events()] == [("Demo, with; marks", False), ("Holiday", True)]
    assert calendar.events()[0]["start"] == "2099-03-09T14:30"
    assert "Demo" in calendar_events.handle({"action": "list", "start": "2099-03-09", "end": "2099-03-10"})
    assert "YYYY-MM-DD" in calendar_events.handle({"action": "add", "title": "x", "start": "tomorrow"})


def test_removing_an_event_asks_and_the_rest_does_not():
    assert legacy_policy._reasons_to_ask("calendar_events", "remove", {}) == []
    for name, action in (("calendar_events", "add"), ("email_draft", "draft"), ("agent_team", "run")):
        assert legacy_policy._reasons_to_ask(name, action, {}) is None
    assert "research:" in agent_team.handle({"action": "list"})


def test_every_tool_file_is_loaded_by_the_app():
    """A declaration the loader rejects is a feature the app does not have."""
    declared = [path.name for path in resource_path("actions").glob("*.py")
                if "\nTOOL = {" in path.read_text(encoding="utf-8")]
    rejected = []
    loaded = discover_actions(actions_dir=resource_path("actions"), lazy=True,
                              logger=lambda text: rejected.append(text) if "rejected" in text else None)
    assert rejected == [] and len(loaded.names()) == len(declared)
    assert {"projects", "documents", "research", "background_tasks", "coding", "agent_team", "email_draft",
            "calendar_events"} <= loaded.names()
    assert loaded.names() <= legacy_policy.KNOWN_TOOLS
    assert loaded.run("calendar_events", {"action": "list"}, {"player": None, "speak": None}) \
        == "No events in that time."
