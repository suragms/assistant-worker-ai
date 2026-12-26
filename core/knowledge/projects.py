"""The user's projects: a name, a folder, a note, and which one is being worked on."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from core import file_safety, safe_store
from core.knowledge.text import words
from core.paths import USER_DATA_DIR

PROJECTS_FILE = USER_DATA_DIR / "projects.json"
MAX_PROJECTS = 50


class ProjectError(ValueError):
    """A message the user can act on."""


def _data() -> dict:
    data = safe_store.read_json(PROJECTS_FILE, {})
    data.setdefault("projects", [])
    data.setdefault("current", "")
    return data


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def all_projects() -> list:
    """Most recently used first."""
    return sorted(_data()["projects"], key=lambda p: p.get("used", ""), reverse=True)


def _folder(folder) -> str:
    if not str(folder or "").strip():
        return ""
    path = Path(str(folder).strip().strip('"')).expanduser()
    if not path.is_dir():
        raise ProjectError(f"There is no folder at {path}.")
    path = path.resolve()
    if file_safety.is_secret(path) or path == Path(path.anchor) or path == Path.home():
        raise ProjectError("Choose the project's own folder, not a whole drive, your home folder or a key folder.")
    return str(path)


def add(name: str, folder: str = "", notes: str = "") -> dict:
    """Add or update the project called `name`, and make it the current one."""
    name = " ".join(str(name or "").split())[:80]
    if not name and folder:
        name = Path(str(folder).strip().strip('"')).name[:80]
    if not name:
        raise ProjectError("Give the project a name.")
    folder = _folder(folder)
    with safe_store.lock:
        data = _data()
        entry = next((p for p in data["projects"] if p["name"].lower() == name.lower()), None)
        if entry is None:
            if len(data["projects"]) >= MAX_PROJECTS:
                raise ProjectError("There are too many projects. Remove one first.")
            entry = {"name": name, "folder": "", "notes": "", "created": _now()}
            data["projects"].append(entry)
        entry["folder"] = folder or entry["folder"]
        entry["notes"] = " ".join(str(notes).split())[:500] or entry["notes"]
        entry["used"] = _now()
        data["current"] = entry["name"]
        safe_store.write_json(PROJECTS_FILE, data)
    return dict(entry)


def find(name: str) -> dict | None:
    """The project the user means by `name`: exactly, then by all the words."""
    asked = str(name or "").strip().lower()
    projects = all_projects()
    if not asked:
        return None
    for project in projects:
        if project["name"].lower() == asked:
            return project
    wanted = set(words(asked)) - {"project"}
    matches = [p for p in projects
               if wanted and wanted <= set(words(f"{p['name']} {Path(p['folder']).name if p['folder'] else ''}"))]
    return matches[0] if len(matches) == 1 else None


def current() -> dict | None:
    data = _data()
    return next((dict(p) for p in data["projects"] if p["name"] == data["current"]), None)


def use(name: str) -> dict:
    project = find(name)
    if project is None:
        raise ProjectError(f"There is no project called {name}.")
    return add(project["name"])


def remove(name: str) -> bool:
    """Forget the project. Its folder and files stay as they are."""
    project = find(name)
    if project is None:
        return False
    with safe_store.lock:
        data = _data()
        data["projects"] = [p for p in data["projects"] if p["name"] != project["name"]]
        if data["current"] == project["name"]:
            data["current"] = ""
        safe_store.write_json(PROJECTS_FILE, data)
    return True
