"""Hand a goal with several parts to the specialist agents."""
from __future__ import annotations

from core import jobs
from core.agents import orchestrator, registry
from core.llm_task import Cancelled
from core.providers.base import ProviderError


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "run")
    goal = " ".join(str(parameters.get("goal") or "").split())
    if action == "list":
        return registry.describe()
    if not goal:
        return "Say what the agents should achieve."
    try:
        if action == "plan":
            steps, by = orchestrator.make_plan(goal)
            problems = orchestrator.review(steps)
            listed = "\n".join(f"{s.id} {s.agent}: {s.tool} {registry.operation(s.tool, s.parameters)} — {s.purpose}"
                               for s in steps)
            return f"Plan by {by}:\n{listed}" + ("\nIt may not run: " + "; ".join(problems) if problems else "")
        if action == "run":
            job = jobs.start("agents", goal, lambda job: orchestrator.run(job, goal))
            return jobs.started_note(job)
        return f"Unknown action: {action}"
    except (jobs.JobError, ProviderError) as error:
        return str(error)
    except Cancelled:
        return "Stopped."


TOOL = {
    "name": "agent_team",
    "description": ("For a goal that needs several kinds of work (for example: find a file, summarise it, then draft "
                    "an email about it): a planner splits it among specialist agents, which run in the background and "
                    "report each step. Do not use it for something one tool does."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["run", "plan", "list"]},
            "goal": {"type": "STRING", "description": "The whole goal in the user's words"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
