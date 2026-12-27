"""Goals with milestones, and the week ahead. Counted from what is kept; nothing is estimated."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from core import calendar, planner, safe_store
from core.knowledge.text import words
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "goals.json"
MAX_GOALS, MAX_MILESTONES = 100, 30
FULL_DAY = 5  # tasks and events on one day


class GoalError(ValueError):
    """A message the user can act on."""


def _clean(text) -> str:
    text = " ".join(str(text or "").split())[:200]
    if not text:
        raise GoalError("Say what the goal or milestone is.")
    return text


def all_goals() -> list:
    return safe_store.read_json(FILE, {}).get("goals", [])


def _save(goals: list) -> None:
    safe_store.write_json(FILE, {"goals": goals})


def _match(items: list, asked: str, key: str, kind: str) -> dict:
    """The one item meant by `asked`: exactly, else by all its words. Never a guess between two."""
    wanted = set(words(asked))
    exact = [i for i in items if i[key].casefold() == str(asked).strip().casefold()]
    found = exact or [i for i in items if wanted and wanted <= set(words(i[key]))]
    if len(found) != 1:
        raise GoalError(f"Which {kind}? " + ", ".join(i[key] for i in (found or items)[:6]) if items
                        else f"There is no {kind} yet.")
    return found[0]


def find(title: str) -> dict:
    return _match(all_goals(), title, "title", "goal")


def add(title: str, due: str = "", project: str = "", milestones: list | tuple = ()) -> dict:
    if due:
        try:
            due = date.fromisoformat(str(due)).isoformat()
        except ValueError:
            raise GoalError("Give the date as YYYY-MM-DD.") from None
    goal: dict = {"title": _clean(title), "due": due or "", "project": " ".join(str(project or "").split())[:80],
            "created": date.today().isoformat(),
            "milestones": [{"text": _clean(m), "done": ""} for m in list(milestones)[:MAX_MILESTONES]]}
    with safe_store.lock:
        goals = all_goals()
        if any(g["title"].casefold() == goal["title"].casefold() for g in goals):
            raise GoalError("There is already a goal with that title.")
        if len(goals) >= MAX_GOALS:
            raise GoalError("There are too many goals. Remove one first.")
        _save([*goals, goal])
    return goal


def _change(title: str, change) -> dict:
    with safe_store.lock:
        goals = all_goals()
        goal = _match(goals, title, "title", "goal")
        change(goal)
        _save(goals)
    return goal


def milestone(title: str, text: str) -> dict:
    def change(goal):
        if len(goal["milestones"]) >= MAX_MILESTONES:
            raise GoalError("That goal has too many milestones.")
        goal["milestones"].append({"text": _clean(text), "done": ""})
    return _change(title, change)


def complete(title: str, text: str) -> dict:
    def change(goal):
        _match(goal["milestones"], text, "text", "milestone")["done"] = date.today().isoformat()
    return _change(title, change)


def remove(title: str) -> bool:
    with safe_store.lock:
        goals = all_goals()
        goal = _match(goals, title, "title", "goal")
        _save([g for g in goals if g is not goal])
    return True


def progress(goal: dict) -> tuple:
    return sum(bool(m["done"]) for m in goal["milestones"]), len(goal["milestones"])


def line(goal: dict, today: date | None = None) -> str:
    done, total = progress(goal)
    said = goal["title"] + (f" ({done} of {total} milestones)" if total else " (no milestones yet)")
    if goal["due"]:
        late = date.fromisoformat(goal["due"]) < (today or date.today()) and (done < total or not total)
        said += f", by {goal['due']}" + (" — past its date" if late else "")
    waiting = next((m["text"] for m in goal["milestones"] if not m["done"]), "")
    return said + (f". Next: {waiting}" if waiting else "")


def describe(today: date | None = None) -> str:
    return "\n".join(line(g, today) for g in all_goals()) or "No goals are kept yet."


def week(now: datetime | None = None) -> str:
    """Seven days from today: what is due and booked on each, and what is outside them."""
    now = now or datetime.now()
    tasks = planner.open_tasks()
    lines = []
    for offset in range(7):
        day = now.date() + timedelta(days=offset)
        start = datetime.combine(day, datetime.min.time())
        found = [t["text"] for t in tasks if t.get("due") == day.isoformat()]
        found += [calendar.line(e) for e in calendar.between(start, start + timedelta(days=1))]
        full = " (full)" if len(found) >= FULL_DAY else ""
        lines.append(f"{day:%a %d %b}: " + (f"{len(found)} thing{'s' if len(found) > 1 else ''}{full}: " + "; ".join(found) if found else "free"))
    overdue = sum(bool(t.get("due")) and t["due"] < now.date().isoformat() for t in tasks)
    lines.append(f"{overdue} overdue, {sum(not t.get('due') for t in tasks)} without a date. "
                 "Calendar events are the ones kept on this PC.")
    soon = [g for g in all_goals() if g["due"] and g["due"] <= (now.date() + timedelta(days=30)).isoformat()]
    if soon:
        lines.append("Goals due within a month:\n" + "\n".join(line(g, now.date()) for g in soon))
    return "\n".join(lines)
