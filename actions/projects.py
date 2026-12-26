"""The user's projects and what was said about them."""
from __future__ import annotations

from core.knowledge import conversations, projects, recall
from core.untrusted import Failed


def manage(parameters: dict) -> str:
    action = str(parameters.get("action") or "list")
    name = str(parameters.get("name") or "")
    try:
        if action == "add":
            project = projects.add(name, parameters.get("folder", ""), parameters.get("notes", ""))
            return f"Saved. The current project is now {_line(project)}"
        if action == "use":
            return f"The current project is now {_line(projects.use(name))}"
        if action == "remove":
            return (f"Removed {name} from the list. Its files are untouched." if projects.remove(name)
                    else f"There is no project called {name}.")
        if action == "search":
            query = str(parameters.get("query") or name)
            hits = recall.search(query, limit=8, kinds={"project", "conversation", "research", "workflow"})
            return recall.describe(hits) or "Nothing kept matches that."
        if action == "conversations":
            notes = conversations.search(str(parameters.get("query") or ""), 8) if parameters.get("query") \
                else conversations.all_notes()[:8]
            return "\n".join(f"{n['date']} {n['project']}: {n['summary']}" for n in notes) \
                or "There are no conversation notes yet."
    except (projects.ProjectError, OSError) as error:
        return Failed(error)
    listed = projects.all_projects()
    if not listed:
        return "No projects are saved yet. Add one with a name and its folder."
    current = projects.current()
    return "\n".join(("* " if current and p["name"] == current["name"] else "  ") + _line(p) for p in listed)


def _line(project: dict) -> str:
    return " — ".join(filter(None, (project["name"], project["folder"], project["notes"])))


TOOL = {
    "name": "projects",
    "description": ("The user's projects (name, folder, notes, which one is current) and notes on past "
                    "conversations. Use it when the user names a project, asks what was discussed before, or "
                    "says which project they are on."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["list", "add", "use", "remove", "search", "conversations"]},
            "name": {"type": "STRING", "description": "The project's name"},
            "folder": {"type": "STRING", "description": "For add: the project's folder on this PC"},
            "notes": {"type": "STRING", "description": "For add: a short note about the project"},
            "query": {"type": "STRING", "description": "For search and conversations: what to look for"},
        },
        "required": ["action"],
    },
    "handler": manage,
}
