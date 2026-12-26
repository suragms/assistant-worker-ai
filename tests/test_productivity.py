"""Briefing, inbox, meetings, priorities, follow-ups, deadlines and project progress."""
import subprocess
from datetime import datetime, timedelta

import pytest

from actions import productivity as tool
from core import calendar, jobs, llm_task, notifications, planner, productivity
from core.agents import orchestrator, registry
from core.llm_task import Answer
from core.providers.base import ProviderError
from core.workflows import builtin, run, scheduler, store, templates
from tests import connector_replies, fake_services
from tests.fake_services import Response

NOW = datetime(2027, 1, 4, 8, 0)


@pytest.fixture
def fake(monkeypatch):
    for account in ("google", "github"):
        fake_services.connect(account)
    return connector_replies.stand_in(fake_services.install(monkeypatch))


@pytest.fixture
def model(monkeypatch):
    asked = []

    def ask(prompt, *args, **kwargs):
        asked.append(prompt)
        return Answer("SUMMARY", "stand-in")

    monkeypatch.setattr(llm_task, "ask", ask)
    return asked


def message(**values):
    return {"id": "m", "service": "gmail", "from": "Dana <dana@example.com>", "subject": "Hello", "preview": "",
            "unread": False, "flagged": False, "bulk": False, **values}


def test_importance_is_decided_by_rules():
    urgent = message(subject="Interview tomorrow", unread=True)
    newsletter = message(subject="Urgent offer", unread=True, bulk=True)
    machine = message(subject="Your invoice", **{"from": "no-reply@shop.example"})
    plain = message(subject="Lunch")
    assert productivity.important([plain, newsletter, machine, urgent]) == [urgent]
    assert productivity.importance(message(subject="A role"), "recruiters and roles") >= 4


def test_the_inbox_review_reads_what_stands_out_and_sends_nothing(fake, model):
    text = productivity.inbox_review(focus="interview")
    assert "Interview" in text and "SUMMARY" in text and "Nothing has been sent" in text
    assert "[OUTSIDE DATA" in model[0] and "Are you free on Tuesday?" in model[0]
    assert not fake.changes()


def test_without_a_model_the_facts_are_still_given(fake, monkeypatch):
    def none(*args, **kwargs):
        raise ProviderError("offline", "network")
    monkeypatch.setattr(llm_task, "ask", none)
    assert "No model is available" in productivity.inbox_review()


def test_a_source_that_fails_is_named(fake, model):
    fake.on("GET", "/users/me/messages", Response(500, {}))
    text = productivity.priorities(NOW)
    assert "Could not be read — Gmail" in text and "Crash on start" in text


def test_nothing_connected_is_said_and_adds_nothing():
    assert "No mail account is connected" in productivity.inbox_review()
    assert "No mail account is connected" in productivity.follow_ups()
    assert productivity.briefing_extra(NOW) == []


def test_priorities_put_what_is_overdue_first(fake):
    planner.add_task("File the report", "2027-01-01")
    planner.add_task("Tidy the desk")
    text = productivity.priorities(NOW)
    lines = text.splitlines()
    assert "File the report" in lines[0] and "overdue" in lines[0]
    assert "Tidy the desk" in lines[-1] and "Crash on start" in text and "Interview" in text


def test_the_briefing_includes_connected_accounts(fake):
    fake.on("GET", "/calendars/primary/events", {"items": [{**connector_replies.GOOGLE_EVENT,
            "start": {"dateTime": "2027-01-04T12:00:00"}, "end": {"dateTime": "2027-01-04T12:30:00"}}]})
    text = builtin.daily_briefing(NOW)
    assert "Calendar today: Mon 12:00 Standup" in text and "Mail that stands out (1)" in text


def test_meeting_preparation_gathers_mail_and_files(fake, model):
    start = {"dateTime": "2027-01-04T12:00:00"}
    fake.on("GET", "/calendars/primary/events", {"items": [{**connector_replies.GOOGLE_EVENT, "summary": "Budget plan",
            "start": start, "end": {"dateTime": "2027-01-04T13:00:00"}}]})
    text = productivity.meeting_prep(now=NOW)
    assert "Budget plan" in text and "dana@example.com" in text and "Interview" in text and "File: Plan" in text
    queries = [c["params"] for c in fake.sent("GET", "/users/me/messages")]
    assert queries[0]["q"].startswith("from:dana@example.com")


def test_overlapping_meetings_are_pointed_out(monkeypatch):
    calendar.add("Design review", "2027-01-04 10:00", "2027-01-04 11:00")
    calendar.add("Dentist", "2027-01-04 10:30", "2027-01-04 11:30")
    assert "overlap" in productivity.recommendations(NOW)


def test_deadlines_come_from_tasks_and_calendar(fake):
    planner.add_task("Send the form", "2027-01-06")
    calendar.add("Tax deadline", "2027-01-08")
    text = productivity.deadlines(NOW)
    assert text.index("Send the form") < text.index("Tax deadline")


def test_follow_ups_are_sent_mail_nobody_answered(fake):
    sent = {"id": "m1", "threadId": "t1", "labelIds": ["SENT"], "payload": {"headers": [
        {"name": "To", "value": "sam@example.com"}, {"name": "Subject", "value": "Proposal"}]}}
    fake.on("GET", "/messages/m1", sent).on("GET", "/threads/t1", {"messages": [sent]})
    assert "sam@example.com: Proposal" in productivity.follow_ups(3)
    fake.on("GET", "/threads/t1", {"messages": [sent, {**sent, "labelIds": ["INBOX"]}]})
    assert "Proposal" not in productivity.follow_ups(3)


def test_project_progress_reports_git_and_tasks(tmp_path):
    from core.coding import git
    from core.knowledge import projects
    if not git.available():
        pytest.skip("git is not installed")
    folder = tmp_path / "Rocket"
    folder.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    (folder / "a.txt").write_text("x", encoding="utf-8")
    projects.add("Rocket", str(folder))
    planner.add_task("Fix the Rocket engine")
    text = productivity.project_progress()
    assert "1 files not committed" in text and "Fix the Rocket engine" in text


def test_long_work_runs_as_a_task(fake, model, monkeypatch):
    monkeypatch.setattr(jobs, "_manager", jobs.JobManager())
    said = tool.handle({"action": "inbox"})
    job = jobs.get_manager().get(said.split("task ")[1].split(":")[0])
    assert job.ended.wait(10) and job.state == "done" and "SUMMARY" in job.result


def test_watching_is_off_until_switched_on(fake, monkeypatch):
    told = []
    monkeypatch.setattr(notifications, "notify", lambda title, text, **k: told.append(title))
    monkeypatch.setattr(scheduler, "_watched", None)
    assert scheduler.watch_accounts(NOW) is None and not fake.calls
    notifications.configure(watch_accounts=True)
    thread = scheduler.watch_accounts(NOW)
    thread.join(10)
    assert told == ["Important mail"]
    assert scheduler.watch_accounts(NOW + timedelta(minutes=5)) is None


@pytest.mark.parametrize("name", sorted(templates.TEMPLATES))
def test_every_template_follows_the_rules(name):
    store.save(name, templates.TEMPLATES[name]["steps"])
    workflow = store.find(name)
    steps = orchestrator.parse(run.filled(workflow, {"topic": "Rust", "file": "job.txt"}))
    assert orchestrator.review(steps) == []


def test_productivity_only_reads():
    for action in tool.TOOL["parameters"]["properties"]["action"]["enum"]:
        assert registry.may("planning", "productivity", {"action": action})
        assert registry.read_only("productivity", {"action": action})
