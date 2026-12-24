"""Offline planner phrases. A time is either understood or asked for."""
from datetime import datetime

import pytest

from core import planner, planner_commands
from core.planner import PlannerError
from core.planner_commands import matches, parse_reminder

NOW = datetime(2026, 12, 24, 14, 0, 20)  # a Thursday


@pytest.mark.parametrize("said, message, when, repeat", [
    ("to call mom at 5", "call mom", "2026-12-24 17:00", "none"),
    ("to call mom at five p m", "call mom", "2026-12-24 17:00", "none"),
    ("at 5 to call mom", "call mom", "2026-12-24 17:00", "none"),
    ("at nine to lock up", "lock up", "2026-12-24 21:00", "none"),
    ("to wake up at 7 am", "wake up", "2026-12-25 07:00", "none"),
    ("tomorrow at 5 to buy two apples", "buy two apples", "2026-12-25 17:00", "none"),
    ("tomorrow morning to stretch", "stretch", "2026-12-25 09:00", "none"),
    ("tomorrow at nine thirty am to pay rent", "pay rent", "2026-12-25 09:30", "none"),
    ("to finish tomorrow's slides at 5 pm", "finish tomorrow's slides", "2026-12-24 17:00", "none"),
    ("in 20 minutes to check the oven", "check the oven", "2026-12-24 14:21", "none"),
    ("in twenty five minutes to stretch", "stretch", "2026-12-24 14:26", "none"),
    ("in 2 days at 10 am to call Ravi", "call Ravi", "2026-12-26 10:00", "none"),
    ("every Monday at 9 to send the report", "send the report", "2026-12-28 09:00", "weekly"),
    ("every day at 21:15 to take medicine", "take medicine", "2026-12-24 21:15", "daily"),
    ("every evening at 8 to walk", "walk", "2026-12-24 20:00", "daily"),
    ("every weekday at 8:30 am to stand up", "stand up", "2026-12-24 08:30", "weekdays"),
    ("on thursday at 1 pm to eat", "eat", "2026-12-31 13:00", "none"),
    ("on 5 january at 10:00 for the dentist", "the dentist", "2027-01-05 10:00", "none"),
    ("every month on the 5th at 10 am to pay rent", "pay rent", "2027-01-05 10:00", "monthly"),
    ("tonight to lock up", "lock up", "2026-12-24 20:00", "none"),
])
def test_times_are_understood(said, message, when, repeat):
    assert parse_reminder(said, NOW) == (message, datetime.fromisoformat(when), repeat)


@pytest.mark.parametrize("said", [
    "to call mom", "tomorrow to call mom", "to look at one thing", "every 2 hours to drink water",
    "every other monday at 9 to report", "every monday and wednesday at 9 to report",
    "in an hour and a half to leave", "at quarter past 9 am to leave", "at 25:00 to leave",
    "at 5 pm and 6 pm to eat", "on 31 february at 9 am to test"])
def test_unclear_times_are_asked_about(said):
    with pytest.raises(PlannerError):
        parse_reminder(said, NOW)


@pytest.mark.parametrize("text, expected", [
    ("Add milk to my shopping list.", ("add_task", "milk")),
    ("add task call the bank", ("add_task", "call the bank")),
    ("What’s left today?", ("list_tasks", "")),
    ("mark milk as done", ("complete_task", "milk")),
    ("remove milk from my list", ("delete_task", "milk")),
    ("note the wifi code is 42", ("add_note", "the wifi code is 42")),
    ("what reminders do I have?", ("list_reminders", "")),
    ("cancel the dentist reminder", ("cancel_reminder", "dentist")),
    ("what's my day?", ("briefing", "")),
    ("remind me to restart computer at 6", ("set_reminder", "to restart computer at 6")),
    ("open notepad", None), ("shut down computer", None), ("set volume to 50", None), ("cancel that", None)])
def test_phrases(text, expected):
    assert matches(text) == expected


def test_offline_route_reaches_the_list_before_other_commands(tmp_path, monkeypatch):
    from core.offline_fallback import OfflineFallbackManager
    monkeypatch.setattr(planner, "PLANNER_FILE", tmp_path / "planner.json")
    manager = OfflineFallbackManager()
    reply, kind = manager.handle_local_intent("add restart computer to my list")
    assert kind == "planner" and "restart computer" in reply
    assert "restart computer" in planner_commands.handle("what's left today")
