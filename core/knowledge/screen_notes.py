"""What the user let the assistant keep about an application: a sentence, never a picture.

Only the answer to an on-screen question calls `add`, so nothing read from a window can put
itself here. The window title is not kept: it often names a file or a person.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from core import safe_store
from core.paths import USER_DATA_DIR
from memory import privacy

FILE = USER_DATA_DIR / "screen_notes.json"
KEPT, MAX_CHARS = 100, 400


def clean(text) -> str:
    """The text as it would be kept, or "" when it must not be kept."""
    text = " ".join(str(text or "").split())[:MAX_CHARS]
    return "" if privacy.sensitive("", text) else text


def _data() -> list:
    return safe_store.read_json(FILE, {}).get("notes", [])


def add(app: str, note: str, problem: str = "") -> dict | None:
    note = clean(note)
    if not note:
        return None
    entry = {"id": uuid.uuid4().hex[:8], "at": datetime.now().isoformat(timespec="seconds"),
             "app": str(app).lower()[:60], "note": note, "problem": clean(problem)}
    with safe_store.lock:
        safe_store.write_json(FILE, {"notes": [*_data(), entry][-KEPT:]})
    return entry


def notes(app: str = "") -> list:
    """Newest first."""
    return [n for n in reversed(_data()) if not app or n["app"] == app.lower()]


def remove(note_id: str) -> bool:
    with safe_store.lock:
        found = _data()
        kept = [n for n in found if n["id"] != note_id]
        safe_store.write_json(FILE, {"notes": kept})
    return len(kept) != len(found)


def forget_all() -> None:
    with safe_store.lock:
        FILE.unlink(missing_ok=True)
        for copy in FILE.parent.glob(f"{FILE.stem}.damaged-*{FILE.suffix}"):
            copy.unlink(missing_ok=True)
