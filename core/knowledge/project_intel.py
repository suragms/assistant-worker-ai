"""What a project is made of and whether it needs attention, read from its folder and your lists.

Only registered projects, or a folder the user names, are looked at. Reading goes through the
coding engine's boundary, so key files and anything outside the folder stay unread.
"""
from __future__ import annotations

import re
import time
from datetime import date
from pathlib import Path

from core import goals, planner
from core.coding import git
from core.coding.repo import _LANGUAGES, CodeError, Repo
from core.knowledge import projects
from core.knowledge.text import words

STALE_DAYS, MANY_TODOS = 30, 10
_MANIFESTS = {"requirements.txt", "pyproject.toml", "package.json", "Cargo.toml", "go.mod", "pom.xml", "Gemfile"}
_FRAMEWORKS = {"flask": "Flask", "django": "Django", "fastapi": "FastAPI", "pyqt6": "PyQt6", "react": "React",
               "next": "Next.js", "vue": "Vue", "express": "Express", "spring": "Spring", "rails": "Rails",
               "torch": "PyTorch", "pandas": "pandas"}
_MARKERS = {".git": "Git", "package.json": "JavaScript", "pyproject.toml": "Python", "requirements.txt": "Python",
            "Cargo.toml": "Rust", "go.mod": "Go", "pom.xml": "Java"}
_TODO = re.compile(r"(#|//|/\*|<!--)\s*(TODO|FIXME|HACK)\b")


def mentions(name: str, text: str) -> bool:
    """Whether the text names the thing: all the words of the name, each at least three letters."""
    wanted = {w for w in words(name) if len(w) > 2}
    return bool(wanted) and wanted <= set(words(text))


def technologies(repo: Repo) -> list:
    files = repo.files()
    counted: dict = {}
    for name in files:
        language = _LANGUAGES.get(Path(name).suffix.lower())
        if language:
            counted[language] = counted.get(language, 0) + 1
    found = sorted(counted, key=lambda n: -counted[n])[:3]
    for name in files:
        if Path(name).name in _MANIFESTS and len(Path(name).parts) <= 2:
            try:
                listed = set(re.findall(r"[a-z0-9]+", repo.read(name).lower()))
            except (CodeError, OSError):
                continue
            found += [label for word, label in _FRAMEWORKS.items() if word in listed and label not in found]
    return found


def facts(project: dict) -> dict:
    out: dict = {"name": project["name"], "folder": project.get("folder", ""), "missing": False,
                 "technologies": [], "readme": None, "tests": None, "todos": 0, "uncommitted": None,
                 "idle_days": None}
    out["tasks"] = [t for t in planner.open_tasks() if mentions(project["name"], t["text"])]
    out["goals"] = [g for g in goals.all_goals() if g["project"].casefold() == project["name"].casefold()]
    if not out["folder"]:
        return out
    try:
        repo = Repo(out["folder"])
    except CodeError:
        out["missing"] = True
        return out
    files = repo.files()
    out["technologies"] = technologies(repo)
    out["readme"] = any(Path(n).name.lower().startswith("readme") for n in files)
    out["tests"] = any(re.search(r"(^|/)(tests?|spec)(/|_|\.)|\.(test|spec)\.", n.lower()) for n in files)
    out["todos"] = sum(1 for _, text in repo._texts() for line in text.splitlines() if _TODO.search(line))
    if git.available() and git.is_repository(repo.root):
        try:
            if not git.risky_settings(repo.root):
                out["uncommitted"] = len(git.changed_files(repo.root))
                last = git.git(repo.root, "log", "-1", "--format=%ct").strip()
                out["idle_days"] = int((time.time() - int(last)) // 86400) if last else None
        except (git.GitError, ValueError, OSError):
            pass  # a repository that cannot be read says nothing about itself
    return out


def attention(found: dict, today: date | None = None) -> list:
    """(weight, reason) for what needs looking at. Each reason is something that was seen."""
    today = today or date.today()
    reasons = []
    if found["missing"]:
        reasons.append((3, "its folder is not there"))
    late = [t for t in found["tasks"] if t.get("due") and t["due"] < today.isoformat()]
    if late:
        reasons.append((3 * len(late), f"{len(late)} overdue task{'s' if len(late) > 1 else ''}"))
    for goal in found["goals"]:
        done, total = goals.progress(goal)
        if goal["due"] and goal["due"] < today.isoformat() and (done < total or not total):
            reasons.append((3, f"goal “{goal['title']}” is past its date"))
    if found["uncommitted"]:
        reasons.append((2, f"{found['uncommitted']} files not committed"))
    if (found["idle_days"] or 0) >= STALE_DAYS:
        reasons.append((1, f"no commit for {found['idle_days']} days"))
    if found["readme"] is False:
        reasons.append((1, "no README"))
    if found["tests"] is False:
        reasons.append((1, "no tests found"))
    if found["todos"] >= MANY_TODOS:
        reasons.append((1, f"{found['todos']} TODO or FIXME comments"))
    return reasons


def review(today: date | None = None) -> str:
    """Every project, the neediest first, with the evidence."""
    rated = []
    for project in projects.all_projects():
        found = facts(project)
        reasons = attention(found, today)
        rated.append((sum(weight for weight, _ in reasons), found, reasons))
    if not rated:
        return "No projects are listed yet. Add one, or ask to look for projects in a folder."
    lines = []
    for _, found, reasons in sorted(rated, key=lambda r: -r[0]):
        about = f" [{', '.join(found['technologies'])}]" if found["technologies"] else ""
        lines.append(f"{found['name']}{about}: "
                     + ("; ".join(reason for _, reason in reasons) if reasons else "nothing stands out"))
    return "\n".join(lines) + "\nBased on folders, git history, your tasks and goals; not on the code's quality."


def discover(folder: str) -> list:
    """(name, path, technologies) for folders one level inside `folder` that look like projects."""
    try:
        root = Repo(folder).root
    except CodeError as error:
        raise projects.ProjectError(str(error)) from None
    known = {p["folder"] for p in projects.all_projects()}
    found = []
    for item in sorted(root.iterdir()):
        if item.is_symlink() or not item.is_dir() or item.name.startswith(".") or str(item) in known:
            pass
        else:
            kinds = [kind for marker, kind in _MARKERS.items() if (item / marker).exists()]
            if kinds:
                tech = list(dict.fromkeys(k for k in kinds if k != "Git"))
                found.append((item.name, str(item), tech))
        if len(found) >= 30:
            break
    return found
