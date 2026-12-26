"""What the mail and calendar services share."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from core import calendar
from core.integrations.base import IntegrationError

_ADDRESS = re.compile(r"^[^@\s,;<>\"'?&]+@[^@\s,;<>\"'?&]+\.[A-Za-z]{2,}$")
BODY_LIMIT = 6000


def addresses(text: str) -> list:
    found = [a.strip() for a in re.split(r"[;,]", str(text or "")) if a.strip()]
    wrong = [a for a in found if not _ADDRESS.match(a)]
    if wrong:
        raise IntegrationError(f"Not an email address: {wrong[0]}. Ask the user for it; do not guess one.")
    return found


def when(text: str) -> datetime:
    try:
        return calendar.parse_when(text)
    except calendar.CalendarError as error:
        raise IntegrationError(str(error)) from None


def span(args: dict, days: int = 7) -> tuple:
    """(from, to) in local time: what was asked, or the coming days from now."""
    start = when(args["start"]) if args.get("start") else datetime.now().replace(second=0, microsecond=0)
    if not args.get("end"):
        return start, start + timedelta(days=days)
    end = when(args["end"])
    if len(args["end"].strip()) <= 10:
        end += timedelta(days=1)  # a day on its own means all of it
    if end <= start:
        raise IntegrationError("The end is before the start.")
    return start, end


def free_time(events: list, start: datetime, end: datetime, day_start: int = 9, day_end: int = 18,
              shortest: int = 30) -> str:
    """Gaps of at least `shortest` minutes in working hours. `events` are (from, to) in local time."""
    lines, day = [], start.date()
    while day <= (end - timedelta(seconds=1)).date() and len(lines) < 14:
        opens = max(start, datetime.combine(day, datetime.min.time()).replace(hour=day_start))
        closes = min(end, datetime.combine(day, datetime.min.time()).replace(hour=day_end))
        gaps, free_from = [], opens
        for busy_from, busy_to in sorted(events):
            if busy_to <= free_from or busy_from >= closes:
                continue
            if busy_from - free_from >= timedelta(minutes=shortest):
                gaps.append((free_from, busy_from))
            free_from = max(free_from, busy_to)
        if closes - free_from >= timedelta(minutes=shortest):
            gaps.append((free_from, closes))
        if day.weekday() < 5 and opens < closes:
            found = ", ".join(f"{a:%H:%M}–{b:%H:%M}" for a, b in gaps) or "no free time"
            lines.append(f"{day:%a %d %b}: {found}")
        day += timedelta(days=1)
    return "\n".join(lines) or "No working days in that range."


def event_line(event: dict) -> str:
    """One event as every calendar service lists it."""
    start = event["start"]
    at = f"{start:%a %d %b}" if event.get("all_day") else f"{start:%a %d %b %H:%M}"
    extra = f" at {event['location']}" if event.get("location") else ""
    people = f" with {', '.join(event['attendees'][:6])}" if event.get("attendees") else ""
    return f"[{event['id']}] {at} {event['title']}{extra}{people}"
