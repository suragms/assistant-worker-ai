"""Microsoft Calendar through Microsoft Graph."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from core.integrations.base import IntegrationError, Service, capabilities, line, limit, read, segment, write
from core.integrations.services._common import addresses, event_line, free_time, span, when
from core.integrations.services._microsoft import GRAPH, MICROSOFT

_UTC = {"Prefer": 'outlook.timezone="UTC"'}


def _utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _local(value: dict) -> datetime:
    found = datetime.fromisoformat(value["dateTime"][:19])
    return found.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


def _event(item: dict) -> dict:
    all_day = bool(item.get("isAllDay"))
    if all_day:  # given as dates at midnight; they mean the day, not a moment
        start = datetime.fromisoformat(item["start"]["dateTime"][:10])
        end = datetime.fromisoformat(item["end"]["dateTime"][:10])
    else:
        start, end = _local(item["start"]), _local(item["end"])
    return {"id": item["id"], "title": line(item.get("subject") or "(no title)", 120), "start": start, "end": end,
            "all_day": all_day, "location": line((item.get("location") or {}).get("displayName"), 120),
            "notes": str(item.get("bodyPreview") or ""),
            "attendees": [a.get("emailAddress", {}).get("address", "") for a in item.get("attendees", [])],
            "busy": item.get("showAs") != "free"}


def events(api, start: datetime, end: datetime, query: str = "", count: int = 50) -> list:
    found = api.get(f"{GRAPH}/me/calendarView", headers=_UTC, params={
        "startDateTime": _utc(start) + "Z", "endDateTime": _utc(end) + "Z", "$orderby": "start/dateTime",
        "$top": count}).get("value", [])
    out = [_event(i) for i in found if not i.get("isCancelled")]
    return [e for e in out if not query or query.lower() in e["title"].lower()]


def _list(api, args):
    start, end = span(args)
    found = events(api, start, end, args.get("query", ""), limit(args, 20, 50))
    return "\n".join(map(event_line, found)) or "No events in that time."


def _free(api, args):
    start, end = span(args, days=5)
    busy = [(e["start"], e["end"]) for e in events(api, start, end, count=250) if e["busy"] and not e["all_day"]]
    return free_time(busy, start, end)


def _moment(value: datetime) -> dict:
    return {"dateTime": _utc(value), "timeZone": "UTC"}


def _times(start: datetime, args: dict, length: timedelta = timedelta(hours=1)) -> tuple:
    end = when(args["end"]) if args.get("end") else start + length
    if end <= start:
        raise IntegrationError("The end is before the start.")
    return start, end


def _prepare_create(api, args):
    start, end = _times(when(args["start"]), args)
    invited = addresses(args.get("attendees", ""))
    lines = [f"Title: {args['title']}", f"From: {start:%a %d %b %Y %H:%M}", f"To: {end:%a %d %b %Y %H:%M}"]
    lines += [f"Where: {args['location']}"] if args.get("location") else []
    lines += [f"Invitations are sent to: {', '.join(invited)}"] if invited else []
    lines += ["", args["body"]] if args.get("body") else []
    event = {"subject": args["title"], "start": _moment(start), "end": _moment(end),
             "location": {"displayName": args.get("location", "")},
             "body": {"contentType": "Text", "content": args.get("body", "")},
             "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in invited]}
    return lines, {"event": event}


def _create(api, args):
    made = api.post(f"{GRAPH}/me/events", json=args["event"])
    return f"Created the event [{made['id']}]."


def _current(api, event_id: str) -> dict:
    return _event(api.get(f"{GRAPH}/me/events/{segment(event_id)}", headers=_UTC))


def _prepare_update(api, args):
    old = _current(api, args["id"])
    change, shown = {}, []
    if args.get("title"):
        change["subject"] = args["title"]
        shown.append(f"  title: {args['title']}")
    if args.get("location"):
        change["location"] = {"displayName": args["location"]}
        shown.append(f"  where: {args['location']}")
    if args.get("body"):
        change["body"] = {"contentType": "Text", "content": args["body"]}
        shown.append(f"  description: {args['body']}")
    if args.get("start") or args.get("end"):
        start = when(args["start"]) if args.get("start") else old["start"]
        start, end = _times(start, args, old["end"] - old["start"])
        change["start"], change["end"] = _moment(start), _moment(end)
        shown.append(f"  time: {start:%a %d %b %H:%M} to {end:%a %d %b %H:%M}")
    if not change:
        raise IntegrationError("Say what to change: title, start, end, location or body.")
    lines = [f"Event: {event_line(old)}", "Changes:", *shown]
    if old["attendees"]:
        lines.append(f"The others are told: {', '.join(old['attendees'])}")
    return lines, {"id": old["id"], "change": change}


def _update(api, args):
    api.patch(f"{GRAPH}/me/events/{segment(args['id'])}", json=args["change"])
    return "Changed the event."


def _prepare_delete(api, args):
    old = _current(api, args["id"])
    lines = [f"Delete the event: {event_line(old)}"]
    if old["attendees"]:
        lines.append(f"The others are told: {', '.join(old['attendees'])}")
    return lines, {"id": old["id"]}


def _delete(api, args):
    api.delete(f"{GRAPH}/me/events/{segment(args['id'])}")
    return "Deleted the event."


SERVICE = Service(
    id="outlook_calendar", name="Microsoft Calendar", account=MICROSOFT,
    read_scopes=("Calendars.Read",), write_scopes=("Calendars.ReadWrite",),
    check=lambda api: api.get(f"{GRAPH}/me")["userPrincipalName"],
    capabilities=capabilities(
        read("list", "events between start and end (default the coming week)", _list, "start end query"),
        read("free", "free working hours between start and end", _free, "start end"),
        write("create", "add an event", _create, _prepare_create, "title start end location body attendees",
              "title start"),
        write("update", "change an event", _update, _prepare_update, "id title start end location body", "id"),
        write("delete", "delete an event", _delete, _prepare_delete, "id", "id"),
    ),
)
