"""Tasks, notes and reminder records, kept in one file on this PC.

The AI tools, the offline commands and the Planner screen all use these functions.
Reminder records only describe jobs; actions/reminder.py owns the system scheduler.
"""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from core.paths import USER_DATA_DIR

PLANNER_FILE = USER_DATA_DIR / "planner.json"
LISTS = ("tasks", "notes", "reminders")
REPEATS = ("none", "daily", "weekdays", "weekly", "monthly")
MAX_TEXT = 1000

_lock = threading.RLock()
_listeners: list = []
_FILLER = {"the", "a", "an", "my", "to", "task", "note", "reminder", "about", "for", "one"}


class PlannerError(ValueError):
    """A message the user can act on."""


# ── Storage ──────────────────────────────────────────────────────────────────

def _load() -> dict:
    try:
        raw = PLANNER_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        raw = "{}"
    except OSError as exc:  # never mistake an unreadable file for an empty one
        raise PlannerError(f"The planner file could not be read: {exc}") from None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
        for name in LISTS:
            items = data.setdefault(name, [])
            if not isinstance(items, list) or not all(isinstance(i, dict) and "id" in i for i in items):
                raise ValueError
        data["next_id"] = int(data.get("next_id", 1))
        return data
    except (ValueError, TypeError):
        aside = PLANNER_FILE.with_name(f"planner.damaged-{datetime.now():%Y%m%d-%H%M%S}.json")
        try:
            os.replace(PLANNER_FILE, aside)
        except OSError as exc:
            raise PlannerError(f"The planner file is damaged and could not be set aside: {exc}") from None
        raise PlannerError(f"The planner file was damaged. It was kept as {aside.name}; "
                           "a new one starts with your next request.") from None


@contextmanager
def _edit():
    """Load, change, save. An exception inside leaves the file as it was."""
    with _lock:
        data = _load()
        yield data
        try:
            PLANNER_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = PLANNER_FILE.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, PLANNER_FILE)
        except OSError as exc:
            raise PlannerError(f"The planner could not be saved: {exc}") from None
    for callback in tuple(_listeners):
        try:
            callback()
        except RuntimeError:  # a window that no longer exists
            unsubscribe(callback)


def subscribe(callback) -> None:
    _listeners.append(callback)


def unsubscribe(callback) -> None:
    if callback in _listeners:
        _listeners.remove(callback)


def _clean(text) -> str:
    text = " ".join(str(text or "").split())
    if not text:
        raise PlannerError("What should it say?")
    if len(text) > MAX_TEXT:
        raise PlannerError(f"That is too long; keep it under {MAX_TEXT} characters.")
    return text


def _add(kind: str, item: dict) -> dict:
    with _edit() as data:
        item = {"id": data["next_id"], **item, "created": datetime.now().isoformat(timespec="seconds")}
        data["next_id"] += 1
        data[kind].append(item)
    return item


def items(kind: str) -> list:
    with _lock:
        return _load()[kind]


def _label(item: dict) -> str:
    return item.get("text") or item.get("message") or ""


def _words(text: str) -> list:
    clean = "".join(c if c.isalnum() else " " for c in str(text).casefold())
    return [w for w in clean.split() if w not in _FILLER]


def find(kind: str, query, among=None) -> dict:
    """One item by number, exact text or words. Never guesses between several."""
    choices = [i for i in items(kind) if among is None or among(i)]
    singular = kind[:-1]
    text = " ".join(str(query or "").casefold().split()).lstrip("#")
    if not text:
        raise PlannerError(f"Which {singular}?")
    exact = [i for i in choices if _label(i).casefold() == text]
    if not exact and text.isdigit():
        exact = [i for i in choices if i["id"] == int(text)]
    wanted = _words(text)
    found = exact or [i for i in choices if wanted and set(wanted) <= set(_words(_label(i)))]
    if not found:
        raise PlannerError(f"I could not find a {singular} matching '{query}'.")
    if len(found) > 1:
        raise PlannerError(f"Which {singular}? " + "; ".join(f"#{i['id']} {_label(i)}" for i in found[:6]))
    return found[0]


def update(kind: str, item_id: int, **changes) -> dict:
    if "text" in changes:
        changes["text"] = _clean(changes["text"])
    with _edit() as data:
        for item in data[kind]:
            if item["id"] == item_id:
                item.update(changes)
                return dict(item)
        raise PlannerError(f"That {kind[:-1]} no longer exists.")


def remove(kind: str, item_id: int) -> dict:
    with _edit() as data:
        for index, item in enumerate(data[kind]):
            if item["id"] == item_id:
                return data[kind].pop(index)
        raise PlannerError(f"That {kind[:-1]} no longer exists.")


def restore(kind: str, item: dict) -> None:
    """Put a removed item back, for undo."""
    with _edit() as data:
        if all(i["id"] != item["id"] for i in data[kind]):
            data[kind].append(item)


# ── Tasks and notes ──────────────────────────────────────────────────────────

def add_task(text: str, due: str = "") -> dict:
    if due:
        try:
            due = date.fromisoformat(str(due)).isoformat()
        except ValueError:
            raise PlannerError("Give the due date as YYYY-MM-DD.") from None
    return _add("tasks", {"text": _clean(text), "due": due or "", "done": False})


def set_due(item_id: int, due: str) -> dict:
    """A new day for a task; empty takes the date off."""
    if due:
        try:
            due = date.fromisoformat(str(due)).isoformat()
        except ValueError:
            raise PlannerError("Give the due date as YYYY-MM-DD.") from None
    return update("tasks", item_id, due=due or "")


def add_note(text: str) -> dict:
    return _add("notes", {"text": _clean(text)})


def open_tasks() -> list:
    """Dated tasks first, soonest on top."""
    return sorted((t for t in items("tasks") if not t.get("done")),
                  key=lambda t: (t.get("due") or "9999", t["id"]))


def set_done(item_id: int, done: bool = True) -> dict:
    when = datetime.now().isoformat(timespec="seconds") if done else ""
    return update("tasks", item_id, done=done, done_at=when)


# ── Reminders ────────────────────────────────────────────────────────────────

def next_occurrence(first: datetime, repeat: str, now: datetime) -> datetime | None:
    """When it fires next after `now`; None when a one-time reminder is past."""
    if repeat == "none":
        return first if first > now else None
    fits = {"daily": lambda d: True,
            "weekdays": lambda d: d.weekday() < 5,
            "weekly": lambda d: d.weekday() == first.weekday(),
            "monthly": lambda d: d.day == first.day}[repeat]
    day = max(first, datetime.combine(now.date(), first.time()))
    while day <= now or not fits(day):
        day += timedelta(days=1)
    return day


def reserve_id() -> int:
    """A number for a reminder before its system job exists."""
    with _edit() as data:
        number = data["next_id"]
        data["next_id"] += 1
    return number


def save_reminder(item: dict) -> None:
    with _edit() as data:
        data["reminders"].append(item)


def upcoming(now: datetime | None = None) -> list:
    """(when, reminder) pairs still to come, soonest first."""
    now = now or datetime.now()
    found = []
    for item in items("reminders"):
        when = next_occurrence(datetime.fromisoformat(item["when"]), item.get("repeat", "none"), now)
        if when:
            found.append((when, item))
    return sorted(found, key=lambda pair: (pair[0], pair[1]["id"]))


def forget_past(now: datetime | None = None) -> None:
    keep = {item["id"] for _, item in upcoming(now)}
    if any(i["id"] not in keep for i in items("reminders")):
        with _edit() as data:
            data["reminders"] = [i for i in data["reminders"] if i["id"] in keep]


# ── Wording ──────────────────────────────────────────────────────────────────

def say_when(when: datetime, now: datetime | None = None) -> str:
    days = (when.date() - (now or datetime.now()).date()).days
    day = {0: "today", 1: "tomorrow"}.get(days) or (
        f"{when:%A}" if 1 < days < 7 else f"{when:%A} {when.day} {when:%B}" + (f" {when.year}" if days > 300 else ""))
    return f"{day} at {when:%H:%M}"


def say_repeat(first: datetime, repeat: str) -> str:
    return {"daily": "every day", "weekdays": "every weekday", "weekly": f"every {first:%A}",
            "monthly": f"every month on day {first.day}"}[repeat] + f" at {first:%H:%M}"


def say_reminder(when: datetime, item: dict, now: datetime | None = None) -> str:
    repeat = item.get("repeat", "none")
    timing = say_when(when, now) if repeat == "none" else (
        say_repeat(datetime.fromisoformat(item["when"]), repeat) + f", next {say_when(when, now)}")
    return f"#{item['id']} {item['message']}: {timing}"


def say_task(task: dict, today: date | None = None) -> str:
    today, due = today or date.today(), task.get("due")
    if not due:
        return f"#{task['id']} {task['text']}"
    days = (date.fromisoformat(due) - today).days
    word = "overdue" if days < 0 else {0: "due today", 1: "due tomorrow"}.get(days, f"due {due}")
    return f"#{task['id']} {task['text']} ({word})"


def briefing(weather: str = "", now: datetime | None = None) -> str:
    now = now or datetime.now()
    lines = [f"{now:%A}, {now.day} {now:%B}, {now:%H:%M}."]
    if weather:
        lines.append(weather)
    today = [pair for pair in upcoming(now) if pair[0].date() == now.date()]
    lines.append("Reminders today: " + "; ".join(f"{w:%H:%M} {i['message']}" for w, i in today) + "."
                 if today else "No more reminders today.")
    tasks = open_tasks()
    if tasks:
        shown = "; ".join(say_task(t, now.date()) for t in tasks[:10])
        lines.append(f"Open tasks ({len(tasks)}): {shown}{'; and more' if len(tasks) > 10 else ''}.")
    else:
        lines.append("No open tasks.")
    return "\n".join(lines)
