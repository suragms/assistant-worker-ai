"""How what the assistant keeps is connected: worked out when asked, from the lists themselves.

Nothing extra is stored, so removing a task, project or fact removes its links. A link is either
one the user or the app set (a project's technology, a goal's project, a file inside a folder) or
a name found in a text, which is weaker and is labelled so.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from core import calendar, goals, planner
from core.coding.repo import CodeError, Repo
from core.knowledge import conversations, project_intel, projects
from core.knowledge.text import words

SET, NAMED = 1.0, 0.6


@dataclass(frozen=True)
class Link:
    source: tuple  # (kind, name)
    relation: str
    target: tuple
    confidence: float


def _people() -> list:
    from memory import memory_manager
    return [(row["key"].replace("_", " "), row["value"]) for row in memory_manager.all_entries_for_ui()
            if row["category"] == "relationships" and not row["expired"]]


def _texts() -> list:
    """(kind, name, text) for everything that can mention a project or a person."""
    now = datetime.now()
    found = [("task", t["text"], t["text"]) for t in planner.open_tasks()]
    found += [("event", e["title"], f"{e['title']} {e.get('notes', '')}")
              for e in calendar.between(now - timedelta(days=30), now + timedelta(days=60))]
    found += [("conversation", f"{n['date']}: {n['summary'][:80]}", f"{n['project']} {n['summary']}")
              for n in conversations.all_notes()[:200]]
    return found


def links() -> list:
    from core.documents import library
    found: list = []
    listed = projects.all_projects()
    texts = _texts()
    documents = library.entries()
    for project in listed:
        node = ("project", project["name"])
        folder = project.get("folder")
        if folder:
            try:
                found += [Link(node, "uses technology", ("technology", t), SET)
                          for t in project_intel.technologies(Repo(folder))]
            except CodeError:
                pass
            found += [Link(node, "holds document", ("document", d["name"]), SET) for d in documents
                      if Path(d["path"]).is_relative_to(folder)]
        found += [Link(node, "has goal", ("goal", g["title"]), SET) for g in goals.all_goals()
                  if g["project"].casefold() == project["name"].casefold()]
        found += [Link(node, "is named in", (kind, name), NAMED) for kind, name, text in texts
                  if project_intel.mentions(project["name"], text)]
    for person, about in _people():
        names = [w for w in about.split() if w[:1].isupper() and len(w) > 2][:2]
        for name in names[:1]:
            found += [Link(("person", f"{name} ({person})"), "is named in", (kind, title), NAMED)
                      for kind, title, text in texts if project_intel.mentions(name, text)]
    return list(dict.fromkeys(found))


def related(asked: str, limit: int = 40) -> str:
    """Everything linked to what `asked` names, with how each link is known."""
    wanted = set(words(asked)) - {"project"}
    lines = []
    for link in links():
        if any(wanted and wanted <= set(words(node[1])) for node in (link.source, link.target)):
            how = "set by you or read from the folder" if link.confidence == SET else "named in the text"
            what = link.target[1] if link.relation == "uses technology" else " ".join(link.target)
            lines.append(f"{' '.join(link.source)} — {link.relation} {what} ({how})")
    return "\n".join(lines[:limit]) or f"Nothing is linked to “{asked}”."
