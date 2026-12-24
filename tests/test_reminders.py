"""Reminders: what is given to the system scheduler, listing and cancelling."""
import ast
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from actions import reminder as module
from core import planner

NS = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"


@pytest.fixture
def windows(tmp_path, monkeypatch):
    """A fake schtasks that keeps the submitted XML."""
    tasks = {}

    def run(args, **_kwargs):
        assert args[0] == "schtasks"
        name = args[args.index("/TN") + 1]
        if args[1] == "/Create":
            tasks[name] = ET.fromstring(Path(args[args.index("/XML") + 1]).read_text(encoding="utf-16").split("\n", 1)[1])
        ok = name in tasks and not (args[1] == "/Delete" and tasks.get("locked"))
        if args[1] == "/Delete" and ok:
            del tasks[name]
        return SimpleNamespace(returncode=0 if ok else 1, stdout="", stderr="")

    monkeypatch.setattr(planner, "PLANNER_FILE", tmp_path / "planner.json")
    monkeypatch.setattr(module, "_get_os", lambda: "windows")
    monkeypatch.setattr(module, "_scripts_dir", lambda: tmp_path)
    monkeypatch.setattr(subprocess, "run", run)
    return tasks


def tomorrow(days=1):
    return f"{datetime.now() + timedelta(days=days):%Y-%m-%d}"


def ask(**parameters):
    return module.reminder(parameters)


def test_same_minute_reminders_are_separate_and_cancel_alone(windows, tmp_path):
    ask(date=tomorrow(), time="09:00", message="dentist")
    ask(date=tomorrow(), time="09:00", message="call mom")
    assert len(windows) == 2 and len(list(tmp_path.glob("Assistant*.py"))) == 2
    assert "dentist" in ask(action="list") and "tomorrow at 09:00" in ask(action="list")
    assert "Cancelled" in ask(action="cancel", message="the dentist one")
    assert len(windows) == 1 and len(list(tmp_path.glob("Assistant*.py"))) == 1
    assert "dentist" not in ask(action="list")


@pytest.mark.parametrize("repeat, path", [
    ("daily", "ScheduleByDay/DaysInterval"), ("weekdays", "ScheduleByWeek/DaysOfWeek/Friday"),
    ("weekly", "ScheduleByWeek/DaysOfWeek"), ("monthly", "ScheduleByMonth/Months/December")])
def test_repeating_triggers(windows, tmp_path, repeat, path):
    day = datetime.now().replace(day=1) + timedelta(days=40)
    assert "Reminder set" in ask(date=f"{day.replace(day=5):%Y-%m-%d}", time="09:00", message="x", repeat=repeat)
    (task,) = windows.values()
    trigger = task.find(f"{NS}Triggers/{NS}CalendarTrigger")
    assert trigger.find("/".join(NS + part for part in path.split("/"))) is not None
    assert "unlink" not in next(tmp_path.glob("Assistant*.py")).read_text(encoding="utf-8")


def test_message_is_never_code(windows, tmp_path):
    text = "Don't pay $(calc) \u2019; calc # 😀 R&D"
    ask(date=tomorrow(), time="09:00", message=text)
    tree = ast.parse(next(tmp_path.glob("Assistant*.py")).read_text(encoding="utf-8"))
    stored = next(n.value.value for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "message")
    assert stored == text
    assert module._powershell_text(text) == "'" + text.replace("'", "''").replace("\u2019", "\u2019" * 2) + "'"


def test_record_stays_when_the_system_refuses_to_cancel(windows):
    ask(date=tomorrow(), time="09:00", message="dentist")
    windows["locked"] = True
    assert "still set" in ask(action="cancel", message="dentist")
    assert "dentist" in ask(action="list")


def test_refusals(windows):
    assert "already passed" in ask(date=tomorrow(-1), time="09:00", message="x")
    assert "days 1 to 28" in ask(date="2027-01-31", time="09:00", message="x", repeat="monthly")
    assert "date and a time" in ask(message="x")
    assert not windows and ask(action="list") == "No reminders are set."


def test_failed_scheduling_is_not_listed(windows, monkeypatch):
    monkeypatch.setattr(module, "_schedule_windows", lambda *a: "")
    assert "couldn't register" in ask(date=tomorrow(), time="09:00", message="x")
    assert planner.items("reminders") == []
