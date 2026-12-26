"""Notice steps the user repeats, to offer saving them as a workflow. Off unless switched on.

Only tool and operation names are written down, never what was asked or what was in it.
"""
from __future__ import annotations

import time
from datetime import date

from core import safe_store
from core.paths import USER_DATA_DIR
from memory.config_manager import load_api_keys

FILE = USER_DATA_DIR / "habits.json"
TIMES, DAYS = 3, 2
# Looking around is not a routine worth saving.
_IGNORED = frozenset({"recall_memory", "save_memory", "manage_memory", "system_status", "screen_process",
                      "close_camera", "shutdown_assistant", "undo", "background_tasks", "feedback"})
_current: list = []
_last_used = 0.0
IDLE_SECONDS = 60.0  # this long with no further step and the request is taken to be over


def enabled() -> bool:
    return bool(load_api_keys().get("learn_habits"))


def used(tool: str, operation: str = "") -> None:
    global _last_used
    if tool in _IGNORED or not enabled():
        return
    step = f"{tool}:{operation}" if operation else tool
    if not _current or _current[-1] != step:
        _current.append(step)
    del _current[:-8]
    _last_used = time.monotonic()


def idle_habit() -> str:
    """request_ended, once nothing has been done for a while; otherwise ''."""
    if _current and time.monotonic() - _last_used >= IDLE_SECONDS:
        return request_ended()
    return ""


def request_ended(today: date | None = None) -> str:
    """Close what one request did. Returns those steps when they have just become a habit, once."""
    steps, _current[:] = list(_current), []
    if len(steps) < 2 or not enabled():
        return ""
    key, today = " → ".join(steps), (today or date.today()).isoformat()
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        seen = data.setdefault(key, {"times": 0, "days": [], "offered": False})
        seen["times"] += 1
        seen["days"] = sorted({*seen["days"], today})[-DAYS:]
        habit = not seen["offered"] and seen["times"] >= TIMES and len(seen["days"]) >= DAYS
        seen["offered"] = seen["offered"] or habit
        safe_store.write_json(FILE, dict(list(data.items())[-200:]))
    return key if habit else ""


def forget_all() -> None:
    _current.clear()
    FILE.unlink(missing_ok=True)
