"""The saved workflows and the record of their runs."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from core import safe_store
from core.agents import orchestrator, registry
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "workflows.json"
RUNS_FILE = USER_DATA_DIR / "workflow_runs.json"
MAX_IMPORT = 200_000  # bytes
EVERY = ("day", "weekday", "week")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class WorkflowError(ValueError):
    """A sentence for the user."""


def _agent_for(tool: str, parameters: dict) -> str:
    return next((name for name in registry.AGENTS if registry.may(name, tool, parameters)), "")


def checked_steps(raw) -> list:
    """Steps as they are stored, or why not. Only what some agent may do can be saved."""
    if not isinstance(raw, list) or not raw:
        raise WorkflowError("A workflow needs at least one step.")
    items = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("tool"):
            raise WorkflowError("Each step needs a tool.")
        parameters = item.get("parameters") if isinstance(item.get("parameters"), dict) else {}
        items.append({**item, "parameters": parameters,
                      "agent": item.get("agent") or _agent_for(item["tool"], parameters)})
    try:
        steps = orchestrator.parse(items)
    except Exception as error:
        raise WorkflowError(str(error))
    problems = orchestrator.review(steps)
    if problems:
        raise WorkflowError("These steps cannot be saved: " + "; ".join(problems[:5]))
    return [{"id": s.id, "agent": s.agent, "tool": s.tool, "parameters": s.parameters, "purpose": s.purpose,
             "needs": s.needs} for s in steps]


def checked_schedule(schedule) -> dict | None:
    if not schedule:
        return None
    every = str(schedule.get("every") or "").lower()
    if every not in EVERY:
        raise WorkflowError("A schedule is every day, every weekday or every week.")
    try:
        at = datetime.strptime(str(schedule.get("at") or ""), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise WorkflowError("Give the time as HH:MM.")
    out = {"every": every, "at": at}
    if every == "week":
        day = str(schedule.get("day") or "").lower()
        if day not in DAYS:
            raise WorkflowError("Say which day of the week.")
        out["day"] = day
    return out


def all_workflows() -> list:
    return sorted(safe_store.read_json(FILE, {}).values(), key=lambda w: w["name"].casefold())


def find(name: str) -> dict:
    wanted = " ".join(str(name or "").split()).casefold()
    everything = all_workflows()
    for test in (lambda n: n == wanted, lambda n: wanted and wanted in n):
        found = [w for w in everything if test(w["name"].casefold())]
        if len(found) == 1:
            return found[0]
    raise WorkflowError(f"No single workflow matches “{name}”. " +
                        ("Saved: " + ", ".join(w["name"] for w in everything) if everything else "None are saved."))


def _change(name: str, change) -> None:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        change(data, name.casefold())
        safe_store.write_json(FILE, data)


def save(name: str, steps, *, description: str = "", schedule=None, inputs: dict | None = None,
         now: datetime | None = None) -> dict:
    """Create a workflow, or replace the one of the same name."""
    name = " ".join(str(name or "").split())[:60]
    if not name:
        raise WorkflowError("Give the workflow a name.")
    now = now or datetime.now()
    workflow = {"name": name, "description": " ".join(str(description).split())[:300], "steps": checked_steps(steps),
                "schedule": checked_schedule(schedule), "inputs": {str(k): str(v)[:500] for k, v in (inputs or {}).items()},
                "enabled": True, "updated": now.isoformat(timespec="seconds"),
                # A schedule starts from now: a time already past today does not fire at once.
                "last_due": now.isoformat(timespec="minutes")}
    old = safe_store.read_json(FILE, {}).get(name.casefold())
    _change(name, lambda data, key: data.__setitem__(key, workflow))
    if old and old["steps"] != workflow["steps"]:
        from core import improve  # it imports this module
        improve.keep(name, old["steps"], "it was replaced")
    return workflow


def export_folder() -> Path:
    from core.documents import export
    return export.folder()


def export(name: str, where: Path | None = None) -> Path:
    """The workflow as a file to keep or share. Its schedule and filled-in values stay here."""
    from core.documents.export import new_path
    found = find(name)
    target = new_path(found["name"], ".json", where or export_folder())
    with target.open("x", encoding="utf-8") as file:
        json.dump({"name": found["name"], "description": found["description"], "steps": found["steps"]},
                  file, indent=2, ensure_ascii=False)
    return target


def import_file(path) -> dict:
    """Save a workflow from a file. It is checked like any other, arrives unscheduled and replaces nothing."""
    path = Path(str(path or "").strip().strip('"')).expanduser()
    try:
        if path.suffix.lower() != ".json" or path.stat().st_size > MAX_IMPORT:
            raise ValueError
        body = json.loads(path.read_text(encoding="utf-8-sig"))
        name, steps = " ".join(str(body["name"]).split())[:54], body["steps"]
        description = body.get("description") or ""
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise WorkflowError("That is not a workflow file.") from None
    taken = {w["name"].casefold() for w in all_workflows()}
    free = next(n for n in (name, *(f"{name} ({i})" for i in range(2, 100))) if n.casefold() not in taken)
    return save(free, steps, description=description)


def set_fields(name: str, **fields) -> None:
    _change(find(name)["name"], lambda data, key: data[key].update(fields))


def remove(name: str) -> str:
    found = find(name)["name"]
    _change(found, lambda data, key: data.pop(key, None))
    return found


def record_run(entry: dict) -> None:
    with safe_store.lock:
        data = safe_store.read_json(RUNS_FILE, {})
        data["runs"] = (data.get("runs", []) + [entry])[-200:]
        safe_store.write_json(RUNS_FILE, data)


def runs(name: str = "") -> list:
    """Newest first. Statuses only: what the steps produced is not kept."""
    found = safe_store.read_json(RUNS_FILE, {}).get("runs", [])
    return [r for r in reversed(found) if not name or r["name"].casefold() == name.casefold()]
