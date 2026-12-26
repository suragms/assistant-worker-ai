"""The day and the work across tasks, calendars, mail and projects. Reads only."""
from __future__ import annotations

from core import jobs, productivity
from core.untrusted import Failed

LONG = {"inbox": lambda job, p: productivity.inbox_review(job, str(p.get("focus") or "")),
        "meetings": lambda job, p: productivity.meeting_prep(job)}


def _days(parameters: dict, default: int) -> int:
    try:
        return int(str(parameters.get("days") or default))
    except ValueError:
        return default


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "briefing").strip().lower()
    if action in LONG:
        title = {"inbox": "Review the inbox", "meetings": "Prepare for meetings"}[action]
        try:
            return jobs.started_note(jobs.start("productivity", title, lambda job: LONG[action](job, parameters)))
        except jobs.JobError as error:
            return Failed(str(error))
    if action == "briefing":
        from core.workflows import builtin
        return builtin.daily_briefing()
    if action == "priorities":
        return productivity.priorities()
    if action == "recommend":
        return productivity.recommendations()
    if action == "deadlines":
        return productivity.deadlines(days=_days(parameters, 7))
    if action == "follow_ups":
        return productivity.follow_ups(_days(parameters, 3))
    if action == "project":
        return productivity.project_progress(str(parameters.get("project") or ""))
    return Failed("Choose briefing, inbox, meetings, priorities, recommend, deadlines, follow_ups or project.")


TOOL = {
    "name": "productivity",
    "description": ("The user's day and work, across tasks, calendars, mail and projects: daily briefing, important "
                    "mail with suggested replies (inbox), preparation for coming meetings (meetings), what to do "
                    "first (priorities), advice on today (recommend), coming deadlines, sent mail still unanswered "
                    "(follow_ups) and how a project stands (project). Reads only."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["briefing", "inbox", "meetings", "priorities", "recommend",
                                                  "deadlines", "follow_ups", "project"]},
            "focus": {"type": "STRING", "description": "What to look for in the inbox, such as recruiters"},
            "days": {"type": "STRING", "description": "How many days, for deadlines and follow_ups"},
            "project": {"type": "STRING", "description": "The project's name; empty for the current one"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
