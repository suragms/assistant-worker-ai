"""Events kept on this PC, with import from and export to the .ics files calendars use."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from core import safe_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "calendar.json"
KEPT = 2000


class CalendarError(ValueError):
    """A sentence for the user."""


def parse_when(text: str) -> datetime:
    """"2026-03-09 14:30" or a date on its own."""
    text = str(text or "").strip().replace("T", " ")
    for form in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, form)
        except ValueError:
            continue
    raise CalendarError("Give the date as YYYY-MM-DD, with HH:MM for a time.")


def events() -> list:
    """Soonest first."""
    return sorted(safe_store.read_json(FILE, {}).get("events", []), key=lambda e: e["start"])


def _event(title: str, start: datetime, end: datetime, location: str = "", notes: str = "", all_day: bool = False,
           uid: str = "") -> dict:
    title = " ".join(str(title).split())[:200]
    if not title:
        raise CalendarError("The event needs a title.")
    if end < start:
        raise CalendarError("The event ends before it starts.")
    return {"id": uuid.uuid4().hex[:8], "uid": uid or f"{uuid.uuid4().hex}@assistant", "title": title,
            "start": start.isoformat(timespec="minutes"), "end": end.isoformat(timespec="minutes"),
            "location": " ".join(str(location).split())[:200], "notes": str(notes).strip()[:1000], "all_day": all_day}


def _store(new: list) -> None:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        uids = {e["uid"] for e in new}
        data["events"] = ([e for e in data.get("events", []) if e["uid"] not in uids] + new)[-KEPT:]
        safe_store.write_json(FILE, data)


def add(title: str, start: str, end: str = "", location: str = "", notes: str = "") -> dict:
    begins = parse_when(start)
    all_day = len(str(start).strip()) <= 10
    ends = parse_when(end) if end else begins + (timedelta(days=1) if all_day else timedelta(hours=1))
    event = _event(title, begins, ends, location, notes, all_day)
    _store([event])
    return event


def remove(event_id: str) -> bool:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        kept = [e for e in data.get("events", []) if e["id"] != event_id]
        if len(kept) == len(data.get("events", [])):
            return False
        data["events"] = kept
        safe_store.write_json(FILE, data)
    return True


def between(start: datetime, end: datetime) -> list:
    return [e for e in events()
            if datetime.fromisoformat(e["start"]) < end and datetime.fromisoformat(e["end"]) > start]


def line(event: dict) -> str:
    begins = datetime.fromisoformat(event["start"])
    when = f"{begins:%a %d %b %Y}" if event["all_day"] else f"{begins:%a %d %b %Y %H:%M}"
    return f"{event['id']} {when} {event['title']}" + (f" ({event['location']})" if event["location"] else "")


# ── .ics ─────────────────────────────────────────────────────────────────────

def _unescape(text: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m[1] in "nN" else m[1], text)


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _stamp(value: str, parameters: str) -> tuple:
    """(local time, all day). A time zone given by name is read as local time."""
    if "VALUE=DATE" in parameters.upper() and "DATE-TIME" not in parameters.upper() or len(value) == 8:
        return datetime.strptime(value[:8], "%Y%m%d"), True
    utc = value.endswith("Z")
    found = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if utc:
        found = found.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    return found, False


def import_ics(path) -> tuple:
    """(how many events came in, how many of them repeat and were taken once only)."""
    path = Path(str(path).strip().strip('"')).expanduser()
    if path.suffix.lower() != ".ics" or not path.is_file() or path.stat().st_size > 5_000_000:
        raise CalendarError("Name a calendar file (.ics) of at most 5 MB.")
    text = re.sub(r"\r?\n[ \t]", "", path.read_text(encoding="utf-8-sig", errors="replace"))
    found, repeating, fields = [], 0, None
    for row in text.splitlines():
        if row == "BEGIN:VEVENT":
            fields = {}
        elif row == "END:VEVENT" and fields is not None:
            try:
                start, all_day = _stamp(*fields["DTSTART"])
                end = _stamp(*fields["DTEND"])[0] if "DTEND" in fields else \
                    start + (timedelta(days=1) if all_day else timedelta(hours=1))
                found.append(_event(_unescape(fields.get("SUMMARY", ("Untitled", ""))[0]), start, end,
                                    _unescape(fields.get("LOCATION", ("", ""))[0]),
                                    _unescape(fields.get("DESCRIPTION", ("", ""))[0]), all_day,
                                    fields.get("UID", ("", ""))[0]))
                repeating += "RRULE" in fields
            except (KeyError, ValueError):
                pass
            fields = None
        elif fields is not None and ":" in row:
            name, value = row.split(":", 1)
            key, _, parameters = name.partition(";")
            fields.setdefault(key.upper(), (value, parameters))
    if not found:
        raise CalendarError("No events were found in that file.")
    _store(found)
    return len(found), repeating


def export_ics(out: Path, since: date | None = None) -> int:
    chosen = [e for e in events() if since is None or e["end"][:10] >= since.isoformat()]
    rows = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Desktop Assistant//EN"]
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for event in chosen:
        start, end = datetime.fromisoformat(event["start"]), datetime.fromisoformat(event["end"])
        times = ([f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"] if event["all_day"]
                 else [f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}"])
        rows += ["BEGIN:VEVENT", f"UID:{event['uid']}", f"DTSTAMP:{now}", *times, f"SUMMARY:{_escape(event['title'])}"]
        rows += [f"LOCATION:{_escape(event['location'])}"] if event["location"] else []
        rows += [f"DESCRIPTION:{_escape(event['notes'])}"] if event["notes"] else []
        rows.append("END:VEVENT")
    rows.append("END:VCALENDAR")
    with out.open("x", encoding="utf-8", newline="") as file:
        file.write("\r\n".join(rows) + "\r\n")
    return len(chosen)
