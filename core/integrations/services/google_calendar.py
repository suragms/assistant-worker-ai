"""Google Calendar: the primary calendar's events and free time."""
from __future__ import annotations

from datetime import datetime, timedelta

from core.integrations.base import IntegrationError, Service, capabilities, line, limit, read, segment, write
from core.integrations.services._common import addresses, event_line, free_time, span, when
from core.integrations.services._google import GOOGLE, SCOPE

API = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def _time(value: dict) -> tuple:
    """(local time, all day)."""
    if value.get("date"):
        return datetime.strptime(value["date"], "%Y-%m-%d"), True
    found = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
    return found.astimezone().replace(tzinfo=None), False


def _event(item: dict) -> dict:
    (start, all_day), (end, _) = _time(item["start"]), _time(item["end"])
    return {"id": item["id"], "title": line(item.get("summary") or "(no title)", 120), "start": start, "end": end,
            "all_day": all_day, "location": line(item.get("location"), 120), "notes": str(item.get("description") or ""),
            "attendees": [a.get("email", "") for a in item.get("attendees", []) if not a.get("self")],
            "busy": item.get("transparency") != "transparent"}


def events(api, start: datetime, end: datetime, query: str = "", count: int = 50) -> list:
    params = {"timeMin": start.astimezone().isoformat(), "timeMax": end.astimezone().isoformat(),
              "singleEvents": "true", "orderBy": "startTime", "maxResults": count}
    if query:
        params["q"] = query
    return [_event(i) for i in api.get(API, params=params).get("items", []) if i.get("status") != "cancelled"]


def _list(api, args):
    start, end = span(args)
    found = events(api, start, end, args.get("query", ""), limit(args, 20, 50))
    return "\n".join(map(event_line, found)) or "No events in that time."


def _free(api, args):
    start, end = span(args, days=5)
    busy = [(e["start"], e["end"]) for e in events(api, start, end, count=250) if e["busy"] and not e["all_day"]]
    return free_time(busy, start, end)


def _moment(value: datetime) -> dict:
    return {"dateTime": value.astimezone().isoformat()}


def _times(start: datetime, args: dict, length: timedelta = timedelta(hours=1)) -> tuple:
    end = when(args["end"]) if args.get("end") else start + length
    if end <= start:
        raise IntegrationError("The end is before the start.")
    return start, end


def _shown(title: str, start: datetime, end: datetime, location: str, invited: list, body: str) -> list:
    return [f"Title: {title}", f"From: {start:%a %d %b %Y %H:%M}", f"To: {end:%a %d %b %Y %H:%M}",
            *([f"Where: {location}"] if location else []),
            *([f"Invitations are sent to: {', '.join(invited)}"] if invited else []), *(["", body] if body else [])]


def _prepare_create(api, args):
    start, end = _times(when(args["start"]), args)
    invited = addresses(args.get("attendees", ""))
    event = {"summary": args["title"], "start": _moment(start), "end": _moment(end),
             "location": args.get("location", ""), "description": args.get("body", ""),
             "attendees": [{"email": a} for a in invited]}
    return _shown(args["title"], start, end, args.get("location", ""), invited, args.get("body", "")), {"event": event}


def _create(api, args):
    made = api.post(API, json=args["event"], params={"sendUpdates": "all" if args["event"]["attendees"] else "none"})
    return f"Created the event [{made['id']}]."


def _current(api, event_id: str) -> dict:
    return _event(api.get(f"{API}/{segment(event_id)}"))


def _prepare_update(api, args):
    old = _current(api, args["id"])
    change = {}
    if args.get("title"):
        change["summary"] = args["title"]
    if args.get("location"):
        change["location"] = args["location"]
    if args.get("body"):
        change["description"] = args["body"]
    if args.get("start") or args.get("end"):
        start = when(args["start"]) if args.get("start") else old["start"]
        start, end = _times(start, args, old["end"] - old["start"])
        change["start"], change["end"] = _moment(start), _moment(end)
    if not change:
        raise IntegrationError("Say what to change: title, start, end, location or body.")
    lines = [f"Event: {event_line(old)}", "Changes:"]
    lines += [f"  {key}: {value['dateTime'] if isinstance(value, dict) else value}" for key, value in change.items()]
    if old["attendees"]:
        lines.append(f"The others are told: {', '.join(old['attendees'])}")
    return lines, {"id": old["id"], "change": change, "tell": bool(old["attendees"])}


def _update(api, args):
    api.patch(f"{API}/{segment(args['id'])}", json=args["change"],
              params={"sendUpdates": "all" if args["tell"] else "none"})
    return "Changed the event."


def _prepare_delete(api, args):
    old = _current(api, args["id"])
    lines = [f"Delete the event: {event_line(old)}"]
    if old["attendees"]:
        lines.append(f"The others are told: {', '.join(old['attendees'])}")
    return lines, {"id": old["id"], "tell": bool(old["attendees"])}


def _delete(api, args):
    api.delete(f"{API}/{segment(args['id'])}", params={"sendUpdates": "all" if args["tell"] else "none"})
    return "Deleted the event."


SERVICE = Service(
    id="google_calendar", name="Google Calendar", account=GOOGLE,
    read_scopes=(SCOPE + "calendar.events.readonly",), write_scopes=(SCOPE + "calendar.events",),
    check=lambda api: api.get(API, params={"maxResults": 1}).get("summary", "your calendar"),
    capabilities=capabilities(
        read("list", "events between start and end (default the coming week)", _list, "start end query"),
        read("free", "free working hours between start and end", _free, "start end"),
        write("create", "add an event", _create, _prepare_create, "title start end location body attendees",
              "title start"),
        write("update", "change an event", _update, _prepare_update, "id title start end location body", "id"),
        write("delete", "delete an event", _delete, _prepare_delete, "id", "id"),
    ),
)
