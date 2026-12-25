"""Tasks on disk, without typed text, the private part of web addresses or anything shaped like a key."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from core import safe_store
from core.app_logging import redact
from core.orchestration.task_state import Step, StepState, Task, TaskState
from core.paths import CONFIG_DIR

TASKS_FILE = CONFIG_DIR / "tasks.json"


def _bare(address: str) -> str:
    """A web address without sign-in, query or anchor: those carry sessions and searches."""
    try:
        parts = urlsplit(address)
    except ValueError:
        return address
    if parts.scheme.lower() not in ("http", "https"):
        return address
    return urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))


def _bare_words(text: str) -> str:
    return " ".join(_bare(word) for word in str(text).split(" "))


def clean(text: str) -> str:
    return redact(_bare_words(text))


def storable(payload: dict) -> tuple[dict, str]:
    """The copy of an action that may be written down, and what had to be left out."""
    saved = copy.deepcopy(payload)
    arguments = saved.get("arguments") or {}
    missing = ""
    if arguments.pop("text", None) is not None:
        missing = "the text to type"
        saved["reason"] = saved["expected_result"] = ""  # either may repeat what was typed
    for name, value in list(arguments.items()):
        if not isinstance(value, (str, int, float, bool, type(None))):
            del arguments[name]  # nothing the app runs takes one, so it is not worth the risk of keeping
            missing = missing or "a detail of it"
    for holder in (saved, arguments):
        for name, value in list(holder.items()):
            if isinstance(value, str) and clean(value) != value:
                holder[name] = clean(value)
                if name != "reason":  # the reason is shown, never acted on
                    missing = missing or ("the full address" if _bare_words(value) != value else "a key in it")
    return saved, missing


def record(task: Task) -> dict:
    steps = []
    for step in task.steps:
        payload, missing = storable(step.payload)
        steps.append({"payload": payload, "state": step.state.value, "tries": step.tries,
                      "attempted": step.attempted, "checked_by": step.checked_by, "note": clean(step.note),
                      "missing": step.missing or missing})
    return {"title": clean(task.title), "state": task.state.value, "note": clean(task.note),
            "created": task.created, "updated": task.updated, "owner": task.owner, "steps": steps}


def restore(key: str, entry: dict) -> Task:
    steps = [Step(payload=dict(saved["payload"]), state=StepState(saved["state"]), tries=int(saved.get("tries", 0)),
                  attempted=bool(saved.get("attempted")), checked_by=str(saved.get("checked_by", "")),
                  note=str(saved.get("note", "")), missing=str(saved.get("missing", "")))
             for saved in entry["steps"]]
    if not steps:
        raise ValueError("A task has at least one step.")
    return Task(str(key), str(entry.get("title", "")), steps, TaskState(entry["state"]), str(entry.get("note", "")),
                str(entry.get("created", "")), str(entry.get("updated", "")), dict(entry.get("owner") or {}))


class TaskStore:
    KEEP = 30
    DAYS = 30

    def __init__(self, path=None):
        self.path = Path(path or TASKS_FILE)

    def save(self, task: Task) -> None:
        entry = record(task)

        def change(data):
            data[task.id] = entry
            oldest = (datetime.now() - timedelta(days=self.DAYS)).isoformat()
            stamps = {key: str(value.get("updated", "")) if isinstance(value, dict) else ""
                      for key, value in data.items()}
            for number, key in enumerate(sorted(stamps, key=stamps.get, reverse=True)):
                if key != task.id and (number >= self.KEEP or stamps[key] < oldest):
                    del data[key]
        safe_store.update_json(self.path, change)

    def load(self) -> list:
        """Every readable task, the newest first. One damaged record does not lose the rest."""
        tasks = []
        for key, entry in safe_store.read_json(self.path, {}).items():
            try:
                tasks.append(restore(key, entry))
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
        return sorted(tasks, key=lambda task: task.updated, reverse=True)

    def clear(self) -> None:
        with safe_store.lock:
            for old in self.path.parent.glob(f"{self.path.stem}.damaged-*{self.path.suffix}"):
                old.unlink(missing_ok=True)
            safe_store.write_json(self.path, {})
