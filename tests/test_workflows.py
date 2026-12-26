"""Workflows, their schedule, and notifications: what runs, when, what asks, and what is said.

Tool results are stand-ins where noted; the files, the questions on screen and the record are real.
"""
import time
from datetime import datetime, timedelta

import pytest

from actions import workflows
from core import calendar, confirm, jobs, legacy_policy, llm_task, notifications, planner
from core.agents import orchestrator
from core.knowledge import habits
from core.workflows import builtin, run, scheduler, store
from core.workflows.templates import TEMPLATES

NOON = datetime(2026, 3, 11, 12, 0)  # a Wednesday


def step(tool, purpose="", needs=(), **parameters):
    return {"tool": tool, "purpose": purpose or tool, "parameters": parameters, "needs": list(needs)}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(jobs, "_manager", jobs.JobManager(), raising=False)
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: f"ran {name} {args.get('action', '')}")
    shown = []
    notifications.configure(quiet_start="00:00", quiet_end="00:00")  # the tests run at any hour
    monkeypatch.setattr(notifications, "_sink", lambda title, text: shown.append((title, text)))
    return shown


@pytest.fixture
def screen():
    before = (confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending)
    asked = []
    confirm.bind(lambda title, detail: asked.append((title, detail)), lambda: None)
    confirm._pending = None
    yield asked
    confirm._show_cb, confirm._hide_cb, confirm._log_cb, confirm._done_cb, confirm._pending = before


def finished(job):
    assert job.ended.wait(30), job.data
    return job


def wait_until(condition, seconds=5.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(.01)
    return condition()


@pytest.mark.parametrize("name", list(TEMPLATES))
def test_every_template_can_be_saved(name):
    saved = store.save(name, TEMPLATES[name]["steps"])
    assert all(s["agent"] for s in saved["steps"])


@pytest.mark.parametrize("bad", [
    [step("send_message", receiver="x", message_text="hi")],
    [step("file_controller", action="delete", path="x")],
    [step("coding", action="push")],
    [step("file_controller", action="read", path="{{s1}}")],
    [],
])
def test_only_what_an_agent_may_do_can_be_saved(bad):
    with pytest.raises(store.WorkflowError):
        store.save("x", bad)


def test_a_run_is_recorded_without_its_content(monkeypatch):
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: "SECRET-CONTENT")
    store.save("Look", [step("file_controller", action="list", path="downloads")])
    job = finished(run.start("look"))
    assert job.state == "done" and "SECRET-CONTENT" in job.data["report"]
    [entry] = store.runs("Look")
    assert entry["state"] == "done" and entry["steps"] == ["s1 file_controller: done"]
    assert "SECRET" not in store.RUNS_FILE.read_text()


def test_what_was_typed_fills_text_only(monkeypatch):
    store.save("Compare", TEMPLATES["technology comparison"]["steps"])
    with pytest.raises(store.WorkflowError, match="topic"):
        run.start("Compare")
    steps = run.filled(store.find("Compare"), {"topic": "SQLite {x}"})
    assert steps[0]["parameters"]["question"].startswith("Compare SQLite {x}:")
    store.save("Read", [step("file_controller", action="read", path="{where}")])
    assert run.filled(store.find("Read"), {"where": "C:/secret"})[0]["parameters"]["path"] == "{where}"


@pytest.mark.parametrize("allow", [True, False])
def test_an_approval_checkpoint_holds_everything_after_it(screen, monkeypatch, fresh, allow):
    ran = []
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: ran.append(name) or "ok")
    store.save("Gate", [step("approval", message="Go on?"), step("file_controller", action="list")])
    job = run.start("Gate")
    assert wait_until(lambda: screen)
    assert ran == [] and "Go on?" in screen[0][1]
    confirm.resolve(allow)
    finished(job)
    assert bool(ran) is allow
    assert store.runs()[0]["state"] == ("done" if allow else "failed")
    assert allow or ("did not" in fresh[-1][0] or "failed" in fresh[-1][0])


def test_unattended_and_unanswered_means_not_done(monkeypatch, tmp_path, fresh):
    """Nobody at the screen: the step that needs a yes does not happen, and it says so."""
    monkeypatch.setattr(builtin, "downloads", lambda: tmp_path)
    monkeypatch.setattr(confirm, "_show_cb", None)
    (tmp_path / "a.pdf").write_text("x")
    store.save("Sort", TEMPLATES["organize downloaded documents"]["steps"])
    job = finished(run.start("Sort", trigger="schedule"))
    assert job.state == "failed" and (tmp_path / "a.pdf").exists()
    assert "Not allowed" in store.runs()[0]["state"] + fresh[0][1]


def test_sorting_downloads_moves_only_what_was_shown_and_overwrites_nothing(screen, monkeypatch, tmp_path):
    monkeypatch.setattr(builtin, "downloads", lambda: tmp_path)
    (tmp_path / "PDF").mkdir()
    (tmp_path / "PDF" / "a.pdf").write_text("old")
    (tmp_path / "a.pdf").write_text("new")
    (tmp_path / "notes.txt").write_text("n")
    (tmp_path / "setup.exe").write_text("x")
    store.save("Sort", TEMPLATES["organize downloaded documents"]["steps"])
    job = run.start("Sort")
    assert wait_until(lambda: screen)
    assert "a.pdf" in screen[0][1] and "notes.txt" in screen[0][1] and "setup.exe" not in screen[0][1]
    (tmp_path / "late.docx").write_text("arrived after the question")
    confirm.resolve(True)
    assert finished(job).state == "done", job.error
    assert (tmp_path / "PDF" / "a.pdf").read_text() == "old"
    assert (tmp_path / "PDF" / "a (2).pdf").read_text() == "new"
    assert (tmp_path / "Text" / "notes.txt").exists()
    assert (tmp_path / "setup.exe").exists() and (tmp_path / "late.docx").exists()


def test_the_daily_briefing_runs_end_to_end(monkeypatch):
    planner.add_task("Write the report")
    seen = []
    monkeypatch.setattr(llm_task, "ask", lambda prompt, **o: seen.append(prompt) or llm_task.Answer("Today: …", "x"))
    workflows.handle({"action": "run", "name": "daily development briefing"})
    assert wait_until(lambda: store.runs())
    assert store.runs()[0]["state"] == "done", store.runs()[0]["steps"]
    assert "Write the report" in seen[0] and "ran coding git_status" in seen[0]


@pytest.mark.parametrize("schedule, now, expected", [
    ({"every": "day", "at": "09:00"}, NOON, datetime(2026, 3, 11, 9)),
    ({"every": "day", "at": "13:00"}, NOON, datetime(2026, 3, 10, 13)),
    ({"every": "weekday", "at": "09:00"}, datetime(2026, 3, 15, 12), datetime(2026, 3, 13, 9)),
    ({"every": "week", "day": "monday", "at": "09:00"}, NOON, datetime(2026, 3, 9, 9)),
])
def test_when_a_schedule_was_last_due(schedule, now, expected):
    assert scheduler.due_time(schedule, now) == expected


def test_a_schedule_runs_once_and_does_not_pile_up():
    store.save("Daily", [step("file_controller", action="list")], schedule={"every": "day", "at": "09:00"},
               now=datetime(2026, 3, 10, 10))
    assert scheduler.run_due(datetime(2026, 3, 10, 11)) == []  # saved after that day's time
    assert scheduler.run_due(datetime(2026, 3, 11, 9, 1)) == ["Daily"]
    assert scheduler.run_due(datetime(2026, 3, 11, 9, 2)) == []
    assert scheduler.run_due(datetime(2026, 3, 20, 20)) == []  # days missed: not replayed
    assert scheduler.run_due(datetime(2026, 3, 21, 10)) == ["Daily"]
    store.set_fields("Daily", enabled=False)
    assert scheduler.run_due(datetime(2026, 3, 22, 10)) == []


def test_notifications_keep_quiet_hours_limits_and_the_off_switch(fresh):
    notifications.configure(quiet_start="22:00", quiet_end="08:00")
    night = datetime(2026, 3, 11, 23, 0)
    assert notifications.notify("A", "one", now=night) == "held" and fresh == []
    assert notifications.flush(night) == 0
    assert notifications.flush(datetime(2026, 3, 12, 8, 0)) == 1 and fresh == [("A", "one")]
    assert notifications.notify("A", "one", now=datetime(2026, 3, 12, 9)) == "repeated"
    results = [notifications.notify("B", str(n), now=NOON) for n in range(6)]
    assert results == ["delivered"] * 4 + ["held"] * 2
    notifications.configure(enabled=False)
    assert notifications.notify("C", "x", now=NOON) == "off"
    assert notifications.flush(NOON + timedelta(hours=2)) == 0


def test_upcoming_events_and_due_tasks_are_said_once(fresh):
    calendar.add("Stand-up", "2026-03-11 12:10")
    calendar.add("Later", "2026-03-11 18:00")
    planner.add_task("Pay the bill", "2026-03-11")
    scheduler.mention(NOON)
    scheduler.mention(NOON + timedelta(minutes=1))
    assert [t for t, _ in fresh] == ["Coming up", "Tasks due"]
    assert "Stand-up" in fresh[0][1] and "Pay the bill" in fresh[1][1]


def test_a_habit_is_offered_after_the_app_is_idle(monkeypatch):
    monkeypatch.setattr(habits, "enabled", lambda: True)
    for day in ("2026-03-09", "2026-03-10"):
        habits.used("file_controller", "list")
        habits.used("documents", "summarize")
        habits.request_ended(datetime.fromisoformat(day).date())
    habits.used("file_controller", "list")
    habits.used("documents", "summarize")
    assert habits.idle_habit() == ""  # still busy
    monkeypatch.setattr(habits, "_last_used", time.monotonic() - 120)
    assert habits.idle_habit() == "file_controller:list → documents:summarize"


def test_actions_save_schedule_and_delete():
    said = workflows.handle({"action": "save", "template": "check the current project", "every": "weekday", "at": "09:30"})
    assert "Saved" in said and "only while the app is open" in said
    assert "every weekday at 09:30" in workflows.handle({"action": "list"})
    assert "paused" in workflows.handle({"action": "pause", "name": "current project"})
    assert "No single workflow" in workflows.handle({"action": "show", "name": "zzz"})
    assert legacy_policy._reasons_to_ask("workflows", "delete", {}) is not None
    assert legacy_policy._reasons_to_ask("workflows", "run", {}) is None
    assert legacy_policy._reasons_to_ask("workflows", "save", {"template": "x"}) is None
    assert "schedule" in legacy_policy._reasons_to_ask("workflows", "save", {"every": "day", "at": "09:00"})[0]
