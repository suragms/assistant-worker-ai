"""The day across everything connected: mail, meetings, issues, tasks and deadlines.

Everything here only reads. Sorting and dates are worked out by rules, so they are the same
every time and work without a model; a model only writes the summaries, and when there is
none the facts are shown as they are. A source that fails is named, never left out silently.
"""
from __future__ import annotations

import importlib
import re
from datetime import datetime, timedelta
from email.utils import parseaddr

from core import calendar, llm_task, planner, untrusted
from core.integrations import manager
from core.integrations.base import IntegrationError, line
from core.providers.base import ProviderError

MAIL = ("gmail", "outlook_mail")
CALENDARS = ("google_calendar", "outlook_calendar")
_URGENT = re.compile(r"\b(urgent|asap|action required|deadline|due|overdue|today|tomorrow|invoice|payment|offer|"
                     r"interview|recruiter|meeting|reschedul\w*|sign|approve|approval|expir\w*)\b", re.I)
_AUTOMATED = re.compile(r"(no-?reply|do-?not-?reply|newsletter|notifications?@|mailer|marketing)", re.I)
_SMALL = set("the and for with from this that your our meeting call sync weekly daily review about".split())


def _module(service: str):
    return importlib.import_module(f"core.integrations.services.{service}")


class Sources:
    """Reads from whatever is connected, and remembers what could not be read."""

    def __init__(self):
        self.failed: list = []

    def read(self, service: str, label: str, work):
        """`work(api, module)`, or None when the service is off or cannot be read."""
        if manager.level(service) == "off":
            return None
        found = manager.services()[service]
        try:
            return manager.use(service, label, lambda api: work(api, _module(service)))
        except IntegrationError as error:
            self.failed.append(f"{found.name}: {error}")
            return None

    def note(self) -> list:
        return [f"Could not be read — {text}" for text in dict.fromkeys(self.failed)]


def mail(sources: Sources, queries: dict | None = None, count: int = 25) -> list:
    """Recent messages of every connected mailbox, each saying which it came from."""
    queries = queries or {"gmail": "in:inbox newer_than:7d", "outlook_mail": ""}
    found = []
    for service in MAIL:
        messages = sources.read(service, "recent mail", lambda api, m: m.messages(api, queries[service], count))
        found += [{**message, "service": service} for message in messages or []]
    return found


def events(sources: Sources, start: datetime, end: datetime) -> list:
    """This app's events and those of connected calendars, soonest first."""
    found = [{"id": e["id"], "title": e["title"], "start": datetime.fromisoformat(e["start"]),
              "end": datetime.fromisoformat(e["end"]), "all_day": e["all_day"], "location": e["location"],
              "notes": e.get("notes", ""), "attendees": [], "busy": True, "service": "local"}
             for e in calendar.between(start, end)]
    for service in CALENDARS:
        listed = sources.read(service, "events", lambda api, m: m.events(api, start, end))
        found += [{**event, "service": service} for event in listed or []]
    return sorted(found, key=lambda e: (e["start"], e["title"]))


def _when(event: dict) -> str:
    return f"{event['start']:%a %d %b}" if event["all_day"] else f"{event['start']:%a %H:%M}"


# ── mail ─────────────────────────────────────────────────────────────────────

def importance(message: dict, focus: str = "") -> int:
    text = f"{message.get('subject', '')} {message.get('preview', '')}"
    score = 2 * bool(message.get("flagged")) + bool(message.get("unread")) + 2 * bool(_URGENT.search(text))
    if message.get("bulk") or _AUTOMATED.search(message.get("from", "")):
        score -= 3
    wanted = [w for w in re.findall(r"[a-z]{3,}", focus.lower()) if w not in _SMALL]
    if wanted and any(w.rstrip("s") in f"{text} {message.get('from', '')}".lower() for w in wanted):
        score += 4
    return score


def important(messages: list, focus: str = "", least: int = 2) -> list:
    """The ones worth attention, most first."""
    scored = [(importance(m, focus), m) for m in messages]
    return [m for score, m in sorted(scored, key=lambda pair: -pair[0]) if score >= least]


def _mail_line(message: dict) -> str:
    return (f"{line(message['from'], 60)}: {line(message['subject'], 100)}"
            f"  [{message['service']} {message['id']}]")


def _written(instruction: str, material: str, source: str, cancelled) -> str:
    """What a model makes of it, or "" when there is no model to ask."""
    try:
        return llm_task.ask(f"{untrusted.wrap(material, source)}\n\n{instruction}", cancelled=cancelled).text.strip()
    except ProviderError:
        return ""


def inbox_review(job=None, focus: str = "") -> str:
    """The important mail, summarized, with replies suggested. Nothing is sent or changed."""
    cancelled = job.cancelled if job else (lambda: False)
    sources = Sources()
    if job:
        job.progress("Reading recent mail")
    recent = mail(sources)
    if not recent and not sources.failed:
        return "No mail account is connected, or there is no recent mail. Accounts are connected in Workspace → Services."
    chosen = important(recent, focus, least=4 if focus else 2)[:6]
    lines = [f"{len(recent)} recent messages looked at, {len(chosen)} stand out."]
    if chosen:
        material = []
        for message in chosen:
            if job:
                job.progress(f"Reading: {line(message['subject'], 60)}")
            body = sources.read(message["service"], "read", lambda api, m: m._read(api, {"id": message["id"]}))
            material.append(f"Message {message['id']}\n{(body or message['preview'])[:2500]}")
        summary = _written(
            "For each message give: who it is from, one or two sentences on what it wants, any date it names, and, "
            "where an answer is expected, a short suggested reply. Replies are suggestions only; say nothing was sent."
            + (f" The user is looking for: {focus}." if focus else ""),
            "\n\n".join(material), "the user's mail", cancelled)
        lines += ["", *map(_mail_line, chosen), "", summary or "No model is available to summarize them."]
        lines.append("\nNothing has been sent. Say which to answer and you are asked on screen before it goes.")
    return "\n".join(lines + sources.note())


def follow_ups(days: int = 3, now: datetime | None = None) -> str:
    """Mail the user sent that has had no answer for `days` days."""
    now, sources, waiting = now or datetime.now(), Sources(), []
    days = max(1, min(30, days))

    def gmail(api, m):
        sent = m.messages(api, f"in:sent older_than:{days}d newer_than:21d", 20)
        found, seen = [], set()
        for message in sent:
            if message["thread"] in seen:
                continue
            seen.add(message["thread"])
            last = api.get(f"{m.API}/threads/{message['thread']}", params={"format": "metadata"})["messages"][-1]
            if "SENT" in last.get("labelIds", []):  # nobody wrote after the user
                found.append(f"{line(message['to'], 60)}: {line(message['subject'], 100)} (sent {line(message['date'], 16)})")
        return found

    def outlook(api, m):
        base = m.GRAPH + "/me/mailFolders"
        fields = "conversationId,subject,toRecipients,sentDateTime,receivedDateTime"
        sent = api.get(f"{base}/sentitems/messages", params={"$top": 30, "$select": fields,
                                                             "$orderby": "sentDateTime desc"}).get("value", [])
        inbox = api.get(f"{base}/inbox/messages", params={"$top": 50, "$select": fields,
                                                          "$orderby": "receivedDateTime desc"}).get("value", [])
        answered: dict = {}
        for item in inbox:
            key = item.get("conversationId")
            answered[key] = max(answered.get(key, ""), str(item.get("receivedDateTime", "")))
        oldest, newest = (now - timedelta(days=21)).isoformat(), (now - timedelta(days=days)).isoformat()
        found, seen = [], set()
        for item in sent:
            key, when = item.get("conversationId"), str(item.get("sentDateTime", ""))
            if key in seen or not oldest[:19] <= when[:19] <= newest[:19]:
                seen.add(key)
                continue
            seen.add(key)
            if answered.get(key, "") < when:
                to = ", ".join(r.get("emailAddress", {}).get("address", "") for r in item.get("toRecipients", []))
                found.append(f"{line(to, 60)}: {line(item.get('subject'), 100)} (sent {when[:10]})")
        return found

    for service, work in (("gmail", gmail), ("outlook_mail", outlook)):
        waiting += sources.read(service, "follow-ups", work) or []
    head = f"Still unanswered after {days} days:" if waiting else f"Nothing sent more than {days} days ago is waiting."
    if all(manager.level(s) == "off" for s in MAIL):
        head = "No mail account is connected."
    return "\n".join([head, *(f"- {w}" for w in waiting[:15]), *sources.note()])


# ── meetings ─────────────────────────────────────────────────────────────────

def meeting_prep(job=None, now: datetime | None = None) -> str:
    """For the next meetings: who, what mail and which files belong to them, and notes to go in with."""
    now = now or datetime.now()
    cancelled = job.cancelled if job else (lambda: False)
    sources = Sources()
    meetings = [e for e in events(sources, now, now + timedelta(days=2)) if not e["all_day"] and e["start"] >= now][:3]
    if not meetings:
        return "\n".join(["No meetings in the next two days.", *sources.note()])
    parts = []
    for event in meetings:
        if job:
            job.progress(f"Preparing {event['title']}")
        facts = [f"{_when(event)} {event['title']}" + (f" at {event['location']}" if event["location"] else "")]
        if event["attendees"]:
            facts.append("With: " + ", ".join(event["attendees"][:8]))
        if event["notes"]:
            facts.append(f"Description: {line(event['notes'], 600)}")
        people = [parseaddr(a)[1] for a in event["attendees"][:3] if "@" in a]
        if people:
            related = mail(sources, {"gmail": " OR ".join(f"from:{p}" for p in people) + " newer_than:30d",
                                     "outlook_mail": people[0]}, 5)
            facts += [f"Mail: {_mail_line(m)} — {m['preview'][:160]}" for m in related[:6]]
        words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", event["title"]) if w.lower() not in _SMALL]
        if words:
            files = sources.read("google_drive", "related files", lambda api, m: m.files(api, words[0], 5))
            facts += [f"File: {line(f.get('name'), 100)} [{f['id']}]" for f in files or []]
        parts.append("\n".join(facts))
    notes = _written("Write short preparation notes for each meeting: its purpose as far as the facts show it, open "
                     "points from the mail, and what to have ready. Invent nothing.",
                     "\n\n".join(parts), "the user's calendar and mail", cancelled)
    return "\n\n".join([*parts, *([f"Notes:\n{notes}"] if notes else []), *sources.note()])


# ── what to do ───────────────────────────────────────────────────────────────

def _issue_line(item: dict) -> str:
    return f"{str(item.get('repository_url', '')).split('/repos/')[-1]}#{item['number']} {line(item.get('title'), 90)}"


def ranked(sources: Sources, now: datetime) -> list:
    """(score, why, what): everything waiting for the user, most pressing first."""
    found = []
    for task in planner.open_tasks():
        due = str(task.get("due") or "")[:10]
        left = (datetime.fromisoformat(due).date() - now.date()).days if due else None
        score, why = (30, "task")
        if left is not None:
            score, why = ((100, f"task, overdue since {due}") if left < 0 else (90, "task, due today") if left == 0
                          else (70, "task, due tomorrow") if left == 1 else (50, f"task, due {due}") if left <= 7
                          else (25, f"task, due {due}"))
        found.append((score, why, task["text"]))
    for item in sources.read("github", "review requests", lambda api, m: m.review_requests(api)) or []:
        found.append((65, "someone waits for your review", _issue_line(item)))
    for item in sources.read("github", "assigned", lambda api, m: m.assigned(api)) or []:
        found.append((45, "assigned to you", _issue_line(item)))
    for message in important(mail(sources), least=3)[:5]:
        found.append((55, "mail that stands out", _mail_line(message)))
    return sorted(found, key=lambda entry: -entry[0])


def priorities(now: datetime | None = None) -> str:
    sources = Sources()
    found = ranked(sources, now or datetime.now())
    lines = [f"{n}. {what} — {why}" for n, (_, why, what) in enumerate(found[:12], 1)] or ["Nothing is waiting."]
    return "\n".join(lines + sources.note())


def conflicts(found: list) -> list:
    """Pairs of timed, busy events that overlap."""
    timed = [e for e in found if not e["all_day"] and e["busy"]]
    return [(a, b) for i, a in enumerate(timed) for b in timed[i + 1:]
            if b["start"] < a["end"] and (a["title"], a["start"]) != (b["title"], b["start"])]


def recommendations(now: datetime | None = None) -> str:
    """What follows from the day's facts, each said with its reason."""
    now, sources = now or datetime.now(), Sources()
    today = events(sources, now, datetime.combine(now.date(), datetime.min.time()) + timedelta(days=1))
    advice = [f"Two things overlap: {_when(a)} {a['title']} and {_when(b)} {b['title']}. Move one."
              for a, b in conflicts(today)]
    waiting = ranked(sources, now)
    if waiting:
        busy = sum(((e["end"] - e["start"]).total_seconds() for e in today if not e["all_day"] and e["busy"]), 0) / 3600
        advice.append(f"Start with “{waiting[0][2]}” ({waiting[0][1]}).")
        if busy >= 5:
            advice.append(f"About {busy:.0f} hours of meetings remain today, so keep other work small.")
    return "\n".join([*(advice or ["Nothing needs attention beyond the plan you have."]), *sources.note()])


def deadlines(now: datetime | None = None, days: int = 7) -> str:
    now, sources = now or datetime.now(), Sources()
    end = now + timedelta(days=max(1, min(60, days)))
    found = [(datetime.fromisoformat(str(t["due"])[:10]), t["text"]) for t in planner.open_tasks() if t.get("due")
             and str(t["due"])[:10] <= end.date().isoformat()]
    found += [(e["start"], e["title"]) for e in events(sources, now, end)
              if re.search(r"\b(deadline|due|submit|expires?|renewal)\b", e["title"], re.I)]
    lines = [f"{when:%a %d %b}: {what}" + (" (overdue)" if when.date() < now.date() else "")
             for when, what in sorted(found)] or [f"No deadlines in the next {days} days."]
    return "\n".join(lines + sources.note())


def project_progress(name: str = "") -> str:
    """Where a project stands: its commits and open work here, its issues on GitHub, its tasks."""
    from core.coding import git
    from core.knowledge import projects
    project = projects.find(name) if name else projects.current()
    if project is None:
        return f"There is no project called {name}." if name else "There is no current project. Add one first."
    lines, sources, repo = [f"Project: {project['name']}"], Sources(), ""
    folder = project.get("folder")
    if folder and git.available():
        from pathlib import Path
        folder = Path(folder)
        try:
            if git.is_repository(folder) and not git.risky_settings(folder):
                changed = git.changed_files(folder)
                lines.append(f"Branch {git.branch(folder)}, {len(changed)} files not committed.")
                history = git.log(folder, 8)
                lines.append("Recent commits:\n" + history if history else "No commits yet.")
                found = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", git.remote_web(folder) or "")
                repo = found[1] if found else ""
        except Exception as error:  # a broken repository must not hide the rest
            lines.append(f"The repository could not be read ({type(error).__name__}).")
    if repo:
        issues = sources.read("github", "project issues", lambda api, m: m.open_issues(api, repo, 15))
        if issues is not None:
            lines.append(f"Open issues in {repo}: {len(issues)}")
            lines += [f"- {_issue_line(i)}" for i in issues[:10]]
    words = {w for w in re.findall(r"[a-z0-9]{3,}", project["name"].lower())}
    tasks = [t for t in planner.open_tasks() if words & set(re.findall(r"[a-z0-9]{3,}", t["text"].lower()))]
    if tasks:
        lines.append("Open tasks: " + "; ".join(t["text"] for t in tasks[:8]))
    return "\n".join(lines + sources.note())


def briefing_extra(now: datetime) -> list:
    """What the connected accounts add to the daily briefing. Empty when nothing is connected."""
    if all(manager.level(s) == "off" for s in manager.services()):
        return []
    sources = Sources()
    end = datetime.combine(now.date(), datetime.min.time()) + timedelta(days=1)
    lines = []
    outside = [e for e in events(sources, now, end) if e["service"] != "local"]
    if outside:
        lines.append("Calendar today: " + "; ".join(f"{_when(e)} {e['title']}" for e in outside[:10]))
    notable = important(mail(sources))
    if notable:
        lines.append(f"Mail that stands out ({len(notable)}): "
                     + "; ".join(f"{line(m['from'], 40)}: {line(m['subject'], 60)}" for m in notable[:4]))
    for label, work in (("Waiting for your review", lambda api, m: m.review_requests(api)),
                        ("Assigned to you", lambda api, m: m.assigned(api))):
        items = sources.read("github", label.lower(), work)
        if items:
            lines.append(f"{label}: " + "; ".join(map(_issue_line, items[:5])))
    return lines + sources.note()


def watch(now: datetime | None = None) -> None:
    """Told unasked, when the user switched it on: new important mail, meetings about to begin."""
    from core import notifications
    now, sources = now or datetime.now(), Sources()
    for message in important(mail(sources, {"gmail": "in:inbox is:unread newer_than:1d", "outlook_mail": ""}, 10),
                             least=3)[:3]:
        if message["unread"]:
            notifications.notify("Important mail", _mail_line(message).split("  [")[0],
                                 key=f"mail:{message['id']}", now=now)
    soon = now + timedelta(minutes=15)
    for event in events(sources, now, soon):
        if event["service"] != "local" and not event["all_day"] and now <= event["start"] <= soon:
            notifications.notify("Coming up", f"{event['title']} at {event['start']:%H:%M}",
                                 key=f"event:{event['id']}:{event['start']}", now=now)
