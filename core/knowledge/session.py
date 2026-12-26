"""Things to remember only for now ("I'm in a meeting until three"). In memory, never on disk."""
from __future__ import annotations

from datetime import datetime

from memory import privacy

LIMIT = 30
_notes: dict = {}


def note(key: str, value: str) -> str:
    key, value = " ".join(str(key).split())[:60], " ".join(str(value).split())[:300]
    if not key or not value:
        return "Nothing to keep."
    if privacy.sensitive(key, value):
        return "Not kept: passwords, keys, PINs and card numbers are not stored, not even for now."
    _notes.pop(key, None)
    _notes[key] = (datetime.now().strftime("%H:%M"), value)
    while len(_notes) > LIMIT:
        _notes.pop(next(iter(_notes)))
    return f"Noted for now: {key}. It is forgotten when the app closes."


def current() -> list:
    """(key, time, value), oldest first."""
    return [(key, when, value) for key, (when, value) in _notes.items()]


def clear() -> None:
    _notes.clear()
