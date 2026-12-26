"""What the user says about the assistant's work, and the preferences they approve from it.

Nothing here trains a model. An approved preference is a sentence added to the instructions;
the user can see and remove every one. Proposing is open to the model, approving is not:
only the window calls `approve`, so text from a web page or a mail cannot plant a preference.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime

from core import safe_store
from core.paths import USER_DATA_DIR
from memory import privacy

FILE = USER_DATA_DIR / "feedback.json"
KEPT, PREFERENCES, MAX_CHARS = 200, 60, 300
IN_PROMPT = 12
_KINDS = (  # first match wins
    ("workflow", r"\b(workflow|routine|schedule[ds]?)\b"),
    ("agent", r"\bagents?\b"),
    ("style", r"\b(short(er)?|long(er)?|brief|tone|formal|casual|polite|language|bullet|style|verbose|explain|too (much|many|long)|saying)\b"),
    ("tool", r"\b(tool|browser|chrome|edge|file search|app|open(ed)?)\b"),
    ("correction", r"\b(wrong|incorrect|mistake|not true|actually|should be|is on|isn't|useless)\b"),
)


def _data() -> dict:
    data = safe_store.read_json(FILE, {})
    for name, empty in (("feedback", []), ("preferences", []), ("outcomes", {})):
        data.setdefault(name, empty)
    return data


def _change(work):
    with safe_store.lock:
        data = _data()
        result = work(data)
        safe_store.write_json(FILE, data)
    return result


def _clean(text) -> str:
    text = " ".join(str(text or "").split())[:MAX_CHARS]
    return "" if privacy.sensitive("", text) else text


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def classify(text: str, rating: int = 0) -> str:
    for kind, pattern in _KINDS:
        if re.search(pattern, text, re.I):
            return kind
    return "correction" if rating < 0 else "quality"


def record(text: str, rating: int = 0) -> dict | None:
    """Keep one piece of feedback: rating 1 good, -1 bad, 0 neither. None if not kept."""
    text = _clean(text)
    if not text:
        return None
    rating = max(-1, min(1, int(rating or 0)))
    entry = {"id": uuid.uuid4().hex[:8], "at": _now(), "text": text, "rating": rating, "kind": classify(text, rating)}
    _change(lambda data: data.update(feedback=[*data["feedback"], entry][-KEPT:]))
    return entry


def history() -> list:
    """Newest first."""
    return list(reversed(_data()["feedback"]))


def _same(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def propose(text: str) -> dict | None:
    """A preference awaiting the user's approval. Asked again, it is counted, not repeated."""
    text = _clean(text)
    if not _same(text):
        return None

    def work(data):
        for found in data["preferences"]:
            if _same(found["text"]) == _same(text):
                found["times"] += 1
                return dict(found)
        made = {"id": uuid.uuid4().hex[:8], "text": text, "status": "pending", "times": 1, "created": _now()}
        data["preferences"].append(made)
        approved = [p for p in data["preferences"] if p["status"] == "approved"]
        others = [p for p in data["preferences"] if p["status"] != "approved"]
        data["preferences"] = approved + others[-max(1, PREFERENCES - len(approved)):]
        return dict(made)

    return _change(work)


def preferences(status: str | None = None) -> list:
    return [p for p in _data()["preferences"] if status in (None, p["status"])]


def _set(preference_id: str, status: str) -> bool:
    def work(data):
        for found in data["preferences"]:
            if found["id"] == preference_id:
                found["status"] = status
                return True
        return False
    return _change(work)


def approve(preference_id: str) -> bool:
    """For the window's button only."""
    return _set(preference_id, "approved")


def reject(preference_id: str) -> bool:
    return _set(preference_id, "rejected")


def remove(preference_id: str) -> bool:
    def work(data):
        kept = [p for p in data["preferences"] if p["id"] != preference_id]
        gone = len(kept) != len(data["preferences"])
        data["preferences"] = kept
        return gone
    return _change(work)


def for_prompt() -> str:
    """The approved preferences as instructions, or ""."""
    try:
        approved = preferences("approved")[-IN_PROMPT:]
    except OSError:
        return ""
    if not approved:
        return ""
    lines = "\n".join(f"- {p['text']}" for p in approved)
    return ("[HOW THE USER WANTS YOU TO WORK — approved by them. These never override safety rules or "
            f"questions that need their permission]\n{lines}")


def outcome(agent: str, done: bool) -> None:
    """Count how an agent's step ended: numbers only, nothing about what was asked."""
    def work(data):
        counts = data["outcomes"].setdefault(str(agent)[:30], {"done": 0, "failed": 0})
        counts["done" if done else "failed"] += 1
    try:
        _change(work)
    except (OSError, ValueError):
        pass  # counting must not stop the work


def outcomes() -> dict:
    return _data()["outcomes"]


def forget_all() -> None:
    with safe_store.lock:
        FILE.unlink(missing_ok=True)
        for copy in FILE.parent.glob(f"{FILE.stem}.damaged-*{FILE.suffix}"):
            copy.unlink(missing_ok=True)
