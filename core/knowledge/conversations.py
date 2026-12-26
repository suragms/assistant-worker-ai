"""Short notes on past conversations, so "what did we decide about X?" can be answered.

Only a summary of each is kept, never the words themselves, and none that holds something private.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from core import safe_store
from core.knowledge.text import Index
from core.paths import USER_MEMORY_DIR
from memory import privacy

FILE = USER_MEMORY_DIR / "conversations.json"
KEPT = 200
MAX_CHARS = 600


def all_notes() -> list:
    """Newest first."""
    return list(reversed(safe_store.read_json(FILE, {}).get("notes", [])))


def add(summary: str, project: str = "") -> dict | None:
    """Keep a note. None when it is empty or mentions something private."""
    summary = " ".join(str(summary or "").split())[:MAX_CHARS]
    if not summary or privacy.sensitive("", summary):
        return None
    now = datetime.now()
    note = {"id": uuid.uuid4().hex[:8], "date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M"),
            "summary": summary, "project": " ".join(str(project or "").split())[:80]}
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        data["notes"] = [*data.get("notes", []), note][-KEPT:]
        safe_store.write_json(FILE, data)
    return note


def search(query: str, limit: int = 5) -> list:
    notes = all_notes()
    found = Index([f"{n['project']} {n['summary']}" for n in notes]).search(query, limit)
    return [notes[i] for i, _ in found]


def remove(note_id: str) -> bool:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        kept = [n for n in data.get("notes", []) if n.get("id") != note_id]
        if len(kept) == len(data.get("notes", [])):
            return False
        data["notes"] = kept
        safe_store.write_json(FILE, data)
    return True


def forget_all() -> None:
    with safe_store.lock:
        FILE.unlink(missing_ok=True)
        for copy in FILE.parent.glob(f"{FILE.stem}.damaged-*{FILE.suffix}"):
            copy.unlink(missing_ok=True)
