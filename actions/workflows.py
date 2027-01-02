"""Saved workflows: make, change, schedule, run and look back; and notification settings."""
from __future__ import annotations

from core import jobs, notifications
from core.untrusted import Failed
from core.workflows import run, store
from core.workflows.templates import TEMPLATES


def _when(workflow: dict) -> str:
    schedule = workflow.get("schedule")
    if not schedule:
        return "when asked"
    text = f"every {schedule.get('day') or schedule['every']} at {schedule['at']}"
    return text if workflow.get("enabled") else f"{text} (paused)"


def _describe(workflow: dict) -> str:
    steps = "\n".join(f"  {s['id']} {s['tool']} {s['parameters'].get('action', '')} — {s['purpose']}"
                      for s in workflow["steps"])
    return f"{workflow['name']} ({_when(workflow)}): {workflow['description']}\n{steps}"


def _save(parameters: dict) -> str:
    template = str(parameters.get("template") or "").casefold()
    name = parameters.get("name") or template
    given = parameters.get("steps")
    description = parameters.get("description") or ""
    if template:
        if template not in TEMPLATES:
            return Failed("Templates: " + ", ".join(TEMPLATES))
        given, description = TEMPLATES[template]["steps"], description or TEMPLATES[template]["description"]
    elif not given:
        old = store.find(name)  # changing only the schedule of one that exists
        given, description, name = old["steps"], description or old["description"], old["name"]
    inputs = {"topic": parameters["topic"]} if parameters.get("topic") else {}
    schedule = {"every": parameters.get("every"), "at": parameters.get("at"), "day": parameters.get("day")} \
        if parameters.get("every") else None
    workflow = store.save(name, given, description=description, schedule=schedule, inputs=inputs)
    missing = [n for n in run.inputs_needed(workflow) if n not in workflow["inputs"]]
    note = f"\nIt cannot run on a schedule until you give: {', '.join(missing)}." if schedule and missing else ""
    open_only = "\nSchedules run only while the app is open." if schedule else ""
    return f"Saved.\n{_describe(workflow)}{note}{open_only}"


def handle(parameters: dict) -> str:
    action = str(parameters.get("action") or "list")
    name = str(parameters.get("name") or "")
    try:
        if action == "list":
            saved = "\n".join(f"{w['name']} — {_when(w)}" for w in store.all_workflows()) or "None saved yet."
            return f"{saved}\nTemplates: " + "; ".join(f"{n}: {t['description']}" for n, t in TEMPLATES.items())
        if action == "save":
            return _save(parameters)
        if action == "show":
            return _describe(store.find(name))
        if action == "run":
            try:
                store.find(name)
            except store.WorkflowError:
                wanted = name.casefold()
                if wanted not in TEMPLATES:
                    raise
                store.save(wanted, TEMPLATES[wanted]["steps"], description=TEMPLATES[wanted]["description"])
            inputs = {"topic": parameters.get("topic") or ""}
            return jobs.started_note(run.start(name, inputs))
        if action in ("pause", "resume"):
            store.set_fields(name, enabled=action == "resume")
            return f"{store.find(name)['name']}: {'resumed' if action == 'resume' else 'paused'}."
        if action == "export":
            return f"Exported to {store.export(name)}"
        if action == "import":
            return f"Imported, without a schedule.\n{_describe(store.import_file(parameters.get('file')))}"
        if action == "delete":
            return f"Deleted {store.remove(name)}."
        if action == "history":
            found = store.runs(store.find(name)["name"] if name else "")[:10]
            return "\n".join(f"{r['at']} {r['name']} ({r['trigger']}): {r['state']}; {', '.join(r['steps'])}"
                             for r in found) or "No runs yet."
        if action == "notifications":
            enabled = parameters.get("enabled")
            options = notifications.configure(
                enabled=None if enabled is None else str(enabled).lower() in ("true", "1", "yes", "on"),
                quiet_start=parameters.get("quiet_start"), quiet_end=parameters.get("quiet_end"))
            return (f"Notifications are {'on' if options['enabled'] else 'off'}; quiet from "
                    f"{options['quiet_start']} to {options['quiet_end']}.")
        return f"Unknown action: {action}"
    except (store.WorkflowError, jobs.JobError, ValueError, OSError) as error:
        return Failed(error)


TOOL = {
    "name": "workflows",
    "description": ("Saved multi-step tasks. Run one by name ('prepare my daily briefing'), save a template or your "
                    "own steps, schedule it (every day, weekday or week, while the app is open), pause, delete, see "
                    "the history, export it to a file or import one; and set notifications and quiet hours."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["list", "save", "show", "run", "pause", "resume", "delete",
                                                  "history", "notifications", "export", "import"]},
            "name": {"type": "STRING"},
            "file": {"type": "STRING", "description": "For import: the workflow file"},
            "template": {"type": "STRING", "description": "For save: start from this ready-made workflow"},
            "description": {"type": "STRING"},
            "steps": {"type": "ARRAY", "description": "For save without a template; same form as agent steps",
                      "items": {"type": "OBJECT", "properties": {
                          "tool": {"type": "STRING"}, "purpose": {"type": "STRING"},
                          "parameters": {"type": "OBJECT", "properties": {
                              "action": {"type": "STRING"}, "query": {"type": "STRING"}, "text": {"type": "STRING"},
                              "path": {"type": "STRING"}, "file": {"type": "STRING"}, "name": {"type": "STRING"},
                              "instruction": {"type": "STRING"}, "question": {"type": "STRING"},
                              "message": {"type": "STRING"}}}}}},
            "every": {"type": "STRING", "enum": ["day", "weekday", "week"]},
            "at": {"type": "STRING", "description": "HH:MM"},
            "day": {"type": "STRING", "description": "For every week"},
            "topic": {"type": "STRING", "description": "What a template that asks should look into"},
            "enabled": {"type": "STRING", "description": "For notifications: on or off"},
            "quiet_start": {"type": "STRING", "description": "HH:MM"},
            "quiet_end": {"type": "STRING", "description": "HH:MM"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
