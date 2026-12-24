"""The local planner store, its AI tool and the daily briefing."""
from datetime import date, datetime

import pytest

from actions import planner as tool
from core import planner, undo, weather
from core.planner import PlannerError


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(planner, "PLANNER_FILE", tmp_path / "planner.json")
    return planner.PLANNER_FILE


def run(action, text="", **more):
    return tool.planner({"action": action, "text": text, **more})


def test_task_life_and_undo():
    run("add_task", "buy  milk")
    assert "#1 buy milk" in run("list_tasks")
    assert "Done" in run("complete_task", "milk")
    assert run("list_tasks") == "No open tasks."
    undo.undo_last()
    assert "buy milk" in run("list_tasks")
    run("delete_task", "#1")
    undo.undo_last()
    assert [t["id"] for t in planner.open_tasks()] == [1]


def test_two_matches_are_asked_about_and_nothing_changes():
    run("add_task", "call mom")
    run("add_task", "call bank")
    assert run("delete_task", "call").startswith("Which task?")
    assert len(planner.open_tasks()) == 2
    assert "could not find" in run("delete_task", "the")


def test_whole_words_only():
    run("add_task", "book car service")
    assert "could not find" in run("complete_task", "car serv")


def test_numbers_in_text_are_not_taken_for_item_numbers():
    run("add_task", "a")
    run("add_task", "1")
    assert planner.find("tasks", "1")["text"] == "1"


def test_damaged_file_is_kept_aside(store):
    store.write_text("{broken", encoding="utf-8")
    assert "damaged" in run("add_task", "x")
    kept = list(store.parent.glob("planner.damaged-*.json"))
    assert len(kept) == 1 and kept[0].read_text(encoding="utf-8") == "{broken"
    assert "Added" in run("add_task", "x")


def test_unreadable_file_is_not_replaced(store):
    store.mkdir()
    assert "could not be read" in run("add_task", "x")


def test_bad_input_is_refused():
    assert "YYYY-MM-DD" in run("add_task", "x", due="friday")
    assert run("add_task", "  ") == "What should it say?"
    with pytest.raises(PlannerError):
        planner.add_note("x" * 1001)


@pytest.mark.parametrize("first, repeat, expected", [
    ("2026-12-24T09:00", "none", None),
    ("2026-12-24T09:00", "daily", "2026-12-25T09:00"),
    ("2026-12-25T18:00", "weekdays", "2026-12-28T18:00"),
    ("2026-12-21T09:00", "weekly", "2026-12-28T09:00"),
    ("2026-12-05T09:00", "monthly", "2027-01-05T09:00"),
    ("2027-03-01T09:00", "daily", "2027-03-01T09:00")])
def test_next_occurrence(first, repeat, expected):
    now = datetime(2026, 12, 25, 18, 0) if repeat == "weekdays" else datetime(2026, 12, 24, 14, 0)
    result = planner.next_occurrence(datetime.fromisoformat(first), repeat, now)
    assert result == (datetime.fromisoformat(expected) if expected else None)


def test_briefing_has_today_only_reminders_and_dated_tasks_first():
    now = datetime(2026, 12, 24, 14, 0)
    for number, when in enumerate(("2026-12-24T18:00", "2026-12-24T09:00", "2026-12-25T09:00")):
        planner.save_reminder({"id": 50 + number, "message": f"r{number}", "when": when, "repeat": "none"})
    planner.add_task("someday")
    planner.add_task("rent", "2026-12-23")
    text = planner.briefing("Sunny.", now)
    assert "Reminders today: 18:00 r0." in text and "r1" not in text and "r2" not in text
    assert "Sunny." in text and text.index("rent (overdue)") < text.index("someday")
    assert planner.say_task(planner.open_tasks()[0], date(2026, 12, 23)).endswith("(due today)")


class Answer:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


def test_weather_sentence_and_failure(monkeypatch):
    import requests
    answers = [{"results": [{"name": "Kochi", "country": "India", "latitude": 1, "longitude": 2}]},
               {"daily": {"weather_code": [61], "temperature_2m_max": [31.2], "temperature_2m_min": [24.4],
                          "precipitation_probability_max": [80]}}]
    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer(answers.pop(0)))
    assert weather.today("Kochi") == "Weather in Kochi, India: rain, 24 to 31°C, 80% chance of rain."
    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer({}))
    assert weather.today("Nowhere") == ""


def test_offline_briefing_never_uses_the_network(monkeypatch):
    monkeypatch.setattr(weather, "today", lambda city: pytest.fail("network used"))
    assert "No open tasks." in tool.briefing(online=False)
