"""The calendar on this PC: add, list, remove, import and export events."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from core import calendar
from core.documents import export
from core.untrusted import Failed


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "upcoming")
    try:
        if action == "add":
            event = calendar.add(parameters.get("title", ""), parameters.get("start", ""), parameters.get("end", ""),
                                 parameters.get("location", ""), parameters.get("notes", ""))
            return f"Added: {calendar.line(event)}"
        if action == "remove":
            return "Removed." if calendar.remove(str(parameters.get("event") or "")) else "No event has that id."
        if action == "import":
            count, repeating = calendar.import_ics(parameters.get("file", ""))
            extra = f" {repeating} of them repeat; only the first date of each was taken." if repeating else ""
            return f"Imported {count} events.{extra}"
        if action == "export":
            out = export.new_path("calendar", ".ics")
            return f"Saved {calendar.export_ics(out, date.today())} events to {out}."
        if action in ("list", "upcoming"):
            start = calendar.parse_when(parameters["start"]) if parameters.get("start") else datetime.now()
            end = calendar.parse_when(parameters["end"]) if parameters.get("end") else start + timedelta(days=14)
            found = calendar.between(start, end)
            return "\n".join(map(calendar.line, found[:30])) or "No events in that time."
        return f"Unknown action: {action}"
    except (calendar.CalendarError, OSError) as error:
        return Failed(error)


TOOL = {
    "name": "calendar_events",
    "description": ("Events in the calendar kept on this PC (not synced with an online calendar): add, list, remove, "
                    "and import or export .ics files. For a simple alarm use reminder instead."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "list", "upcoming", "remove", "import", "export"]},
            "title": {"type": "STRING"},
            "start": {"type": "STRING", "description": "YYYY-MM-DD HH:MM, or YYYY-MM-DD for a whole day"},
            "end": {"type": "STRING", "description": "Same form; default one hour later"},
            "location": {"type": "STRING"},
            "notes": {"type": "STRING"},
            "event": {"type": "STRING", "description": "For remove: the event's id"},
            "file": {"type": "STRING", "description": "For import: the .ics file"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
