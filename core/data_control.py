"""Everything kept about the user, in one place: a readable copy, an encrypted backup, and removal.

API keys and account sign-ins are never part of it; other settings are. No file in the user's own
folders is touched.
"""
from __future__ import annotations

import base64
import importlib
import json
import re
from datetime import datetime
from pathlib import Path

from core import planner, safe_store, secret_store
from core.paths import CONFIG_FILE

# name in a copy or backup -> (module, attribute holding the file)
STORES = {
    "memory": ("memory.memory_manager", "MEMORY_PATH"),
    "planner": ("core.planner", "PLANNER_FILE"),
    "calendar": ("core.calendar", "FILE"),
    "goals": ("core.goals", "FILE"),
    "projects": ("core.knowledge.projects", "PROJECTS_FILE"),
    "conversations": ("core.knowledge.conversations", "FILE"),
    "screen_notes": ("core.knowledge.screen_notes", "FILE"),
    "preferences_feedback": ("core.feedback", "FILE"),
    "habits": ("core.knowledge.habits", "FILE"),
    "research": ("core.research.history", "FILE"),
    "documents": ("core.documents.library", "FILE"),
    "workflows": ("core.workflows.store", "FILE"),
    "workflow_runs": ("core.workflows.store", "RUNS_FILE"),
    "notifications": ("core.notifications", "FILE"),
    "ai_usage": ("core.providers.usage", "FILE"),
    "agent_history": ("core.observe", "FILE"),
    "workflow_versions": ("core.improve", "FILE"),
    "decisions": ("core.decisions", "FILE"),
    "health_history": ("core.health", "FILE"),
    "service_log": ("core.integrations.audit", "FILE"),
    "unfinished_runs": ("core.agents.checkpoint", "FILE"),
}
MAX_BACKUP = 100 * 1024 * 1024
BACKUP_SUFFIX = ".awbackup"


SETTINGS = CONFIG_FILE
_SECRET = re.compile(r"key|token|secret|passw|credential|pin$", re.IGNORECASE)


def _preferences() -> dict:
    """The settings that are safe to copy: nothing whose name says it is a secret."""
    config = safe_store.read_json(SETTINGS, {})
    return {k: v for k, v in config.items() if not _SECRET.search(k)}


class DataError(ValueError):
    """A sentence for the user."""


def places() -> dict:
    found = {name: Path(getattr(importlib.import_module(module), attr)) for name, (module, attr) in STORES.items()}
    from core import jobs
    if jobs.get_manager().path:
        found["background_tasks"] = Path(jobs.get_manager().path)
    return found


def _collect() -> dict:
    out = {}
    with safe_store.lock:
        for name, path in places().items():
            try:
                out[name] = json.loads(path.read_bytes().decode("utf-8-sig"))
            except FileNotFoundError:
                continue
            except ValueError:
                raise DataError(f"{path.name} is damaged, so no copy was made.") from None
        if preferences := _preferences():
            out["preferences"] = preferences
    return out


def _target(folder: Path | None, name: str, suffix: str) -> Path:
    folder = folder or Path.home() / "Documents"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target, number = folder / f"AssistantWorker-{name}-{stamp}{suffix}", 1
    while target.exists():
        number += 1
        target = folder / f"AssistantWorker-{name}-{stamp}-{number}{suffix}"
    return target


def export(folder: Path | None = None) -> Path:
    """A new readable file with everything. It is not encrypted."""
    data = _collect()
    target = _target(folder, "data", ".json")
    safe_store.write_json(target, {"exported": datetime.now().isoformat(timespec="seconds"), "data": data})
    return target


def backup(folder: Path | None = None) -> Path:
    """Everything, encrypted for this Windows user. Only they, on this PC, can restore it."""
    if not secret_store.AVAILABLE:
        raise DataError("Encrypted backups need Windows. Use export for a readable copy instead.")
    text = json.dumps({"version": 1, "data": _collect()}, ensure_ascii=False)
    target = _target(folder, "backup", BACKUP_SUFFIX)
    with open(target, "x", encoding="ascii") as stream:
        stream.write(secret_store.protect(base64.b64encode(text.encode("utf-8")).decode("ascii")))
    return target


def read_backup(path) -> dict:
    """The stores inside a backup, checked before anything is written."""
    path = Path(str(path or "").strip().strip('"')).expanduser()
    if path.suffix.lower() != BACKUP_SUFFIX or not path.is_file() or path.stat().st_size > MAX_BACKUP:
        raise DataError(f"That is not a backup file ({BACKUP_SUFFIX}).")
    stored = path.read_text(encoding="ascii", errors="replace").strip()
    plain = secret_store.reveal(stored) if stored.startswith(secret_store.PREFIX) else ""
    try:
        bundle = json.loads(base64.b64decode(plain, validate=True).decode("utf-8"))
        data = bundle["data"]
        if bundle["version"] != 1 or not all(isinstance(v, dict) for v in data.values()):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise DataError("The backup cannot be read: it is damaged, or was made by another Windows user.") from None
    return {name: value for name, value in data.items() if name in STORES or name == "preferences"}


def restore(data: dict) -> str:
    """Put the stores of a checked backup back, replacing what is there now."""
    reminders = len(data.get("planner", {}).get("reminders", []))
    with safe_store.lock:
        where = places()
        _cancel_reminders()
        for name, value in data.items():
            if name == "preferences":  # merged: keys saved now stay, and none can arrive from a file
                safe = {k: v for k, v in value.items() if not _SECRET.search(k)}
                safe_store.update_json(SETTINGS, lambda config: config.update(safe))
                continue
            if name == "planner":  # their system jobs are gone: listing them would promise an alert
                value = {**value, "reminders": []}
            safe_store.write_json(where[name], value)
    said = f"Restored: {', '.join(sorted(data)) or 'nothing'}."
    return said + (f" {reminders} reminders were not restored; set them again." if reminders else "")


def _cancel_reminders() -> None:
    from actions import reminder
    for item in list(planner.items("reminders")):
        if "Cancelled" not in reminder.cancel(item):
            raise DataError(f"The system kept the reminder “{item['message']}”, so nothing was changed.")


def delete_all() -> str:
    """For after the user has said so with a button."""
    from core import undo
    from core.documents import library
    from core.providers import history
    from memory import memory_manager
    with safe_store.lock:
        where = places()
        _cancel_reminders()
        memory_manager.forget_all()
        history.clear()
        for name, path in where.items():
            if name == "memory":  # emptied above; watched topics are not about the user
                continue
            path.unlink(missing_ok=True)
            for copy in path.parent.glob(f"{path.stem}.damaged-*{path.suffix}"):
                copy.unlink(missing_ok=True)
        library._cache.clear()
        undo.clear()  # an undo would write a removed item back
    return ("Removed what was kept about you: memory, tasks, notes, reminders, calendar, goals, projects, "
            "history and records. Kept: your own files, earlier copies and backups, settings, API keys, "
            "account sign-ins and the app's log files.")
