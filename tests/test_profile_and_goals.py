"""What the user said stays until they change it; goals and the week are counted, not guessed."""
from datetime import date, datetime

import pytest

from core import calendar, goals, planner
from memory import memory_manager


@pytest.fixture(autouse=True)
def own_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")


def test_a_guess_that_contradicts_the_user_is_put_to_them(tmp_path):
    memory_manager.update_memory({"skills": {"python": {"value": "five years"}}})
    memory_manager.update_memory({"skills": {"python": {"value": "beginner", "source": "inferred"}}})
    [row] = memory_manager.all_entries_for_ui()
    assert row["value"] == "five years" and row["disputed"] == "beginner"
    assert memory_manager.settle("skills", "python", use_new=False)
    [row] = memory_manager.all_entries_for_ui()
    assert row["value"] == "five years" and not row["disputed"]
    memory_manager.update_memory({"skills": {"python": {"value": "expert", "source": "inferred"}}})
    assert memory_manager.settle("skills", "python", use_new=True)
    [row] = memory_manager.all_entries_for_ui()
    assert row["value"] == "expert" and row["source"] == "user" and row["was"][-1]["value"] == "five years"
    assert not memory_manager.settle("skills", "python", use_new=True), "nothing left to settle"


def test_skills_reach_the_assistant_and_can_be_saved_by_name():
    memory_manager.remember("rust", "learning", "skills")
    assert "Rust: learning" in memory_manager.format_memory_for_prompt(memory_manager.load_memory())


def test_a_goal_is_as_far_along_as_its_milestones():
    goal = goals.add("Ship the shop app", due="2026-03-01", project="shop", milestones=["design", "build", "test"])
    assert goals.progress(goal) == (0, 3)
    goals.complete("ship shop", "design")
    assert goals.progress(goals.find("Ship the shop app")) == (1, 3)
    assert "1 of 3" in goals.describe(today=date(2026, 4, 1)) and "past its date" in goals.describe(today=date(2026, 4, 1))
    goals.milestone("shop app", "launch")
    assert goals.progress(goals.find("shop app")) == (1, 4)
    with pytest.raises(goals.GoalError):
        goals.complete("shop app", "nothing like it")
    with pytest.raises(goals.GoalError):
        goals.add("x", due="next week")
    assert goals.remove("shop app") and goals.all_goals() == []


def test_a_finished_task_remembers_when():
    task = planner.add_task("write report")
    assert planner.set_done(task["id"])["done_at"]
    assert not planner.set_done(task["id"], False).get("done_at")


def test_the_week_shows_what_is_on_each_day_and_marks_a_full_one():
    now = datetime(2026, 3, 2, 9, 0)
    for number in range(5):
        planner.add_task(f"task {number}", due="2026-03-03")
    planner.add_task("late", due="2026-02-01")
    planner.add_task("someday")
    calendar.add("standup", "2026-03-04 10:00", "2026-03-04 11:00")
    said = goals.week(now)
    assert "Tue 03 Mar: 5 things (full)" in said and "task 4" in said and "standup" in said
    assert "1 overdue" in said and "1 without a date" in said
    assert "Mon 09 Mar" not in said


def test_the_memory_panel_lets_the_user_settle_a_contradiction(app):
    from widgets.memory_sheet import _Fact
    memory_manager.update_memory({"skills": {"go": {"value": "some"}}})
    memory_manager.update_memory({"skills": {"go": {"value": "expert", "source": "inferred"}}})
    [fact] = memory_manager.all_entries_for_ui()
    shown = _Fact(fact)
    assert "expert" in shown.about.text() and not shown.newer.isHidden()
    shown.newer.click()
    assert shown.value.text() == "expert" and shown.newer.isHidden() and shown.mine.isHidden()
