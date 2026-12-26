"""The planner asks when a goal is unclear, knows the user's projects, and a step that
brings back nothing is not called done."""
import pytest

from core import feedback, jobs, llm_task
from core.agents import orchestrator
from core.knowledge import projects


def plan_with(monkeypatch, reply):
    seen = {}

    def ask_json(prompt, **options):
        seen["prompt"] = prompt
        return reply, "Stand-in"

    monkeypatch.setattr(llm_task, "ask_json", ask_json)
    return seen


def test_an_unclear_goal_gets_a_question_not_a_guess(monkeypatch):
    plan_with(monkeypatch, {"steps": [], "question": "Which project do you mean?"})
    with pytest.raises(jobs.JobError) as asked:
        orchestrator.make_plan("Make slides about it")
    assert asked.value.code == "needs_answer" and str(asked.value) == "Which project do you mean?"


def test_the_planner_is_told_the_projects_and_approved_preferences(monkeypatch, tmp_path):
    projects.add("Shop app", str(tmp_path))
    feedback.approve(feedback.propose("Keep slides to five")["id"])
    seen = plan_with(monkeypatch, {"steps": [{"agent": "planning", "tool": "write", "parameters": {}}]})
    orchestrator.make_plan("Prepare a presentation about my latest project")
    assert "Shop app" in seen["prompt"] and str(tmp_path.resolve()) in seen["prompt"]
    assert "Keep slides to five" in seen["prompt"]


def test_an_empty_result_fails_the_step_and_what_needs_it(monkeypatch):
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, args: "  ")
    steps = orchestrator.parse([{"agent": "research", "tool": "web_search", "parameters": {"query": "x"}},
                                {"agent": "planning", "tool": "write", "parameters": {"instruction": "{{s1}}"}}])
    job = jobs.Job("agents", "goal")
    with pytest.raises(jobs.JobError):
        orchestrator.execute(job, "goal", steps)
    assert [(s.status, s.error["code"]) for s in steps] == [("failed", "no_result"), ("skipped", "earlier_step")]
    assert feedback.outcomes() == {"research": {"done": 0, "failed": 1}}
