"""What is running in the background, and stopping it."""
from __future__ import annotations

from core import jobs


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "status")
    manager = jobs.get_manager()
    task = str(parameters.get("task") or "")
    if action == "cancel":
        if task:
            return "Stopping it." if manager.cancel(task) else f"No running task has the id {task}."
        count = manager.cancel_all()
        return f"Stopping {count} task{'s' * (count != 1)}." if count else "Nothing is running."
    if action == "result":
        job = manager.get(task)
        if job is None:
            return "No task has that id."
        return job.result or (job.error or {}).get("message") or f"It is {job.state}."
    return manager.describe()


TOOL = {
    "name": "background_tasks",
    "description": ("Status, results and cancelling of work running in the background (research, code changes, "
                    "agent plans, workflows). Use when the user asks how it is going or to stop it."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["status", "result", "cancel"]},
            "task": {"type": "STRING", "description": "The task's id; empty cancels everything running"},
        },
        "required": ["action"],
    },
    "handler": "handle",
}
