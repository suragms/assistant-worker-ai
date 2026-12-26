"""What is running in the background: stopping, pausing and finishing it."""
from __future__ import annotations

from core import jobs
from core.agents import checkpoint
from core.untrusted import Failed
from core.workflows import run


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "status")
    manager = jobs.get_manager()
    task = str(parameters.get("task") or "")
    if action == "cancel":
        if task:
            return "Stopping it." if manager.cancel(task) else f"No running task has the id {task}."
        count = manager.cancel_all()
        return f"Stopping {count} task{'s' * (count != 1)}." if count else "Nothing is running."
    if action == "pause":
        return "It pauses before its next step." if manager.pause(task) else \
            f"No running task with steps has the id {task}."
    if action == "resume":
        return "Going on." if manager.resume(task) else f"No paused task has the id {task}."
    if action == "unfinished":
        found = checkpoint.unfinished()
        return "\n".join(f"{r['id']} {r['goal']}: {r['done']} of {r['steps']} steps, {r['when']}"
                         for r in found) or "Nothing is left unfinished."
    if action == "retry":
        try:
            return jobs.started_note(run.resume(task))
        except jobs.JobError as error:
            return Failed(str(error))
    if action == "result":
        job = manager.get(task)
        if job is None:
            return "No task has that id."
        return job.result or (job.error or {}).get("message") or f"It is {job.state}."
    return manager.describe()


TOOL = {
    "name": "background_tasks",
    "description": ("Status, results, pausing and cancelling of work running in the background (research, code "
                    "changes, agent plans, workflows). 'unfinished' lists plans and workflows that did not finish, "
                    "also from before a restart; 'retry' does their remaining steps."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING",
                       "enum": ["status", "result", "cancel", "pause", "resume", "unfinished", "retry"]},
            "task": {"type": "STRING", "description": "The task's id; empty with cancel stops everything running"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
