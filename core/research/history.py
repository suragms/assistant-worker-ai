"""Research done before: the question, the summary and the report, kept on this PC."""
from __future__ import annotations

import uuid
from datetime import datetime

from core import safe_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "research.json"
KEPT = 40
MAX_REPORT = 60_000


def entries() -> list:
    """Newest first."""
    return list(reversed(safe_store.read_json(FILE, {}).get("research", [])))


def add(question: str, summary: str, report: str, sources: int) -> dict:
    entry = {"id": uuid.uuid4().hex[:8], "question": " ".join(question.split())[:300],
             "date": datetime.now().isoformat(timespec="seconds"), "summary": summary[:800],
             "report": report[:MAX_REPORT], "sources": sources}
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        data["research"] = [*data.get("research", []), entry][-KEPT:]
        safe_store.write_json(FILE, data)
    return entry


def find(key: str) -> dict | None:
    """By id, or the newest whose question holds the words; "" means the newest of all."""
    key = str(key or "").strip().lower()
    listed = entries()
    if not key:
        return listed[0] if listed else None
    for entry in listed:
        if entry["id"] == key:
            return entry
    words = key.split()
    return next((e for e in listed if all(w in e["question"].lower() for w in words)), None)


def remove(entry_id: str) -> bool:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        kept = [e for e in data.get("research", []) if e["id"] != entry_id]
        if len(kept) == len(data.get("research", [])):
            return False
        data["research"] = kept
        safe_store.write_json(FILE, data)
    return True
