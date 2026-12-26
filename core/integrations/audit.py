"""What was asked of which service, and how it went. Never what was in it."""
from __future__ import annotations

import json
from datetime import datetime

from core import safe_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "service_log.json"
KEPT = 1000


def record(service: str, operation: str, access: str, outcome: str) -> None:
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "service": service, "operation": operation,
             "access": access, "outcome": outcome}
    try:
        safe_store.update_json(FILE, lambda data: data.update(entries=[*data.get("entries", []), entry][-KEPT:]))
    except (OSError, ValueError):
        pass  # a log that cannot be written must not undo what was done


def entries(count: int = 200) -> list:
    """Newest first."""
    try:
        return list(reversed(safe_store.read_json(FILE, {}).get("entries", [])))[:count]
    except OSError:
        return []


def text(entry: dict) -> str:
    return (f"{entry['at'].replace('T', ' ')}  {entry['service']} · {entry['operation']} "
            f"({entry['access']}): {entry['outcome']}")


def export_lines() -> str:
    return "\n".join(json.dumps(e) for e in entries(KEPT))
