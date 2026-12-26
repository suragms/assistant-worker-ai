"""What is going on right now, told to the model so the user does not have to repeat it.

The current project, unfinished and running work, what is due, notes kept only for now, and
notes on earlier conversations that bear on this request. Short, and marked as data.
"""
from __future__ import annotations

import logging
from datetime import date, datetime

from core import untrusted

logger = logging.getLogger("assistant.knowledge")
MAX_CHARS = 1500


def _project() -> list:
    from core.knowledge import projects
    project = projects.current()
    if not project:
        return []
    where = f" in {project['folder']}" if project["folder"] else ""
    note = f" ({project['notes']})" if project["notes"] else ""
    return [f"Current project: {project['name']}{where}{note}"]


def _work() -> list:
    from core import jobs
    lines = [f"Running in the background: {job.title} (task {job.id})" for job in jobs.get_manager().running()]
    from core.agent_runtime import get_runtime
    task = get_runtime().tasks.unfinished()
    if task:
        lines.append(f"Unfinished computer task: {len(task.steps)} steps, state {task.state.value}. "
                     "\"resume task\" carries on.")
    return lines


def _due(today: date) -> list:
    from core import planner
    lines = []
    for task in planner.open_tasks()[:20]:
        if task.get("due") and task["due"] <= today.isoformat():
            lines.append(f"Due task: {task['text'][:120]} (due {task['due']})")
    for when, item in planner.upcoming()[:3]:
        lines.append(f"Reminder {when:%d %b %H:%M}: {item.get('message', '')[:120]}")
    return lines[:6]


def _for_now() -> list:
    from core.knowledge import session
    return [f"Only for now, said at {when}: {key}: {value}" for key, when, value in session.current()]


def _earlier(query: str) -> list:
    from core.knowledge import conversations
    notes = conversations.search(query, 2) if query.strip() else []
    return [f"Earlier conversation on {n['date']}: {n['summary'][:240]}" for n in notes]


def build(query: str = "", now: datetime | None = None) -> str:
    """"" when there is nothing to tell."""
    now = now or datetime.now()
    lines = []
    for part in (_project, _work, lambda: _due(now.date()), _for_now, lambda: _earlier(query)):
        try:
            lines += part()
        except Exception as error:  # a damaged store must not stop the conversation
            logger.warning("Context was left out: %s", error)
    if not lines:
        return ""
    text = "\n".join(lines)
    return untrusted.wrap(text if len(text) <= MAX_CHARS else text[:MAX_CHARS] + "…", "your notes and state")
