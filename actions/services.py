"""The connected accounts: mail, calendars, files, code, chat and notes."""
from __future__ import annotations

from core.integrations import manager
from core.integrations.base import WRITE, IntegrationError, failed
from core.untrusted import Failed

_PARAMS = {
    "query": "Search words", "id": "The id from a list or search result", "to": "Recipient addresses",
    "cc": "Copy addresses", "subject": "Subject line", "body": "The message or page text",
    "title": "Title of an event, issue or page", "start": "YYYY-MM-DD HH:MM", "end": "YYYY-MM-DD HH:MM",
    "location": "Where", "attendees": "Email addresses to invite", "channel": "Slack channel name or id",
    "repo": "owner/name", "number": "Issue or pull request number", "name": "A file or folder name",
    "folder": "Folder id", "parent": "Notion page id to create under", "limit": "How many results",
}


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "list").strip().lower()
    service = str(parameters.get("service") or "").strip().lower()
    try:
        if action == "list" and not service:
            return manager.describe()
        found = manager.capability(service, action)
        if found is not None and found.access == WRITE:
            return Failed("A change is only made through the on-screen question.")  # the gate does it
        return manager.execute(service, action, parameters)
    except IntegrationError as error:
        return failed(error)


TOOL = {
    "name": "services",
    "description": ("The user's connected accounts: gmail, google_calendar, google_drive, github, slack, "
                    "outlook_mail, outlook_calendar and notion. action 'list' with no service shows what is connected and every "
                    "operation with its values. Then call with service and the operation as action, e.g. "
                    "service gmail, action search, query 'from:recruiter'. Anything that sends, creates, changes "
                    "or removes asks the user on screen. Use ids exactly as a result gave them."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "list, or an operation of the service"},
            "service": {"type": "STRING"},
            **{name: {"type": "STRING", "description": text} for name, text in _PARAMS.items()},
        },
        "required": ["action"],
    },
    "handler": handle,
}
