"""One search over everything the assistant has kept, each answer saying where it came from."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from core.knowledge import semantic
from core.knowledge.text import Index
from memory import privacy

logger = logging.getLogger("assistant.knowledge")
CANDIDATES = 500


@dataclass
class Hit:
    kind: str    # "fact", "conversation", "project", "research", "document", "workflow", "task", "note" or "goal"
    title: str
    text: str
    when: str = ""
    source: str = ""          # where it came from, in words
    confidence: float = 1.0   # 1.0: the user said or made it; lower: worked out
    score: float = 0.0


def _facts() -> list:
    from memory import memory_manager
    hits = []
    for row in memory_manager.all_entries_for_ui():
        if row["expired"] or privacy.sensitive(row["key"], row["value"]):
            continue
        said = {"user": "you said it", "inferred": "worked out, not said"}.get(row.get("source", ""), "remembered")
        hits.append(Hit("fact", f"{row['category']}/{row['key'].replace('_', ' ')}", row["value"],
                        row["updated"], said, float(row.get("confidence", 1.0))))
    return hits


def _conversations() -> list:
    from core.knowledge import conversations
    return [Hit("conversation", n["project"] or "Conversation", n["summary"], n["date"],
                "a summary of a past conversation", 0.8) for n in conversations.all_notes()]


def _projects() -> list:
    from core.knowledge import projects
    return [Hit("project", p["name"], f"{p['name']} {p['notes']} {p['folder']}".strip(), p.get("used", "")[:10],
                "your project list") for p in projects.all_projects()]


def _research() -> list:
    from core.research import history
    return [Hit("research", e["question"], f"{e['question']} {e.get('summary', '')}", e.get("date", "")[:10],
                "research saved on this PC", 0.7) for e in history.entries()]


def _documents() -> list:
    from core.documents import library
    return [Hit("document", d["name"], f"{d['name']} {d['path']}", d.get("added", "")[:10],
                "a document you added") for d in library.entries()]


def _workflows() -> list:
    from core.workflows import store
    return [Hit("workflow", w["name"], f"{w['name']} {w.get('description', '')}", w.get("updated", "")[:10],
                "your workflows") for w in store.all_workflows()]


def _planner() -> list:
    from core import planner
    return ([Hit("task", t["text"], t["text"], t.get("due", ""), "your to-do list") for t in planner.open_tasks()]
            + [Hit("note", "Note", n["text"], "", "your notes") for n in planner.items("notes")])


def _goals() -> list:
    from core import goals
    return [Hit("goal", g["title"], goals.line(g), g["created"], "your goals") for g in goals.all_goals()]


def _decisions() -> list:
    from core import decisions
    return [Hit("decision", d["question"], f"{d['question']} " + (f"chose {d['chosen']}" if d["chosen"] else "open"),
                d["at"][:10], "your decisions") for d in decisions.history()]


SOURCES = (_decisions, _facts, _conversations, _projects, _research, _documents, _workflows, _planner, _goals)


def everything(kinds=None) -> list:
    hits = []
    for source in SOURCES:
        try:
            hits += source()
        except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
            logger.warning("%s could not be searched: %s", source.__name__.strip("_"), error)
    return [h for h in hits if kinds is None or h.kind in kinds]


def search(query: str, limit: int = 8, kinds=None, config: dict | None = None) -> list:
    """The best matches for `query`, ranked by words and, when allowed, by meaning."""
    hits = everything(kinds)[:CANDIDATES]
    if not hits:
        return []
    texts = [f"{h.title} {h.text}" for h in hits]
    words = Index(texts).scores(query)
    top = max(words, default=0.0) or 1.0
    scores = [s / top for s in words]
    vectors = semantic.embed([query, *texts], config)
    if vectors:
        near = [max(0.0, semantic.cosine(vectors[0], v)) for v in vectors[1:]]
        floor = sorted(near)[len(near) // 2]  # what an unrelated text scores here
        spread = (max(near) - floor) or 1.0
        scores = [s * 0.5 + max(0.0, (n - floor) / spread) * 0.5 for s, n in zip(scores, near)]
    for hit, score in zip(hits, scores):
        hit.score = score * (0.6 + 0.4 * hit.confidence)
    return sorted((h for h in hits if h.score > 0.05), key=lambda h: -h.score)[:limit]


def describe(hits: list) -> str:
    """For the model: each match with where it came from and how sure it is."""
    lines = []
    for hit in hits:
        doubt = " (a guess, check with the user)" if hit.confidence < 0.7 and hit.kind == "fact" else ""
        date = f", {hit.when}" if hit.when else ""
        lines.append(f"[{hit.kind}{date}; {hit.source}] {hit.title}: {hit.text[:400]}{doubt}")
    return "\n".join(lines)


def answer(query: str) -> str:
    """What `recall_memory` returns: stored facts as before, then everything else that matches."""
    from memory.memory_manager import search_memory
    facts = search_memory(query, limit=8)
    others = search(query, limit=6, kinds={"conversation", "project", "research", "document", "workflow",
                                           "task", "note", "goal"}) \
        if str(query or "").strip() else []
    return f"{facts}\n\nAlso kept:\n{describe(others)}" if others else facts
