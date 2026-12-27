"""What is confirmed about the user, what is only guessed, and how the work stands. Counted, not judged."""
from __future__ import annotations

from datetime import datetime, timedelta

from core import goals, planner
from core.coding import git
from core.coding.repo import CodeError, Repo
from core.knowledge import projects
from memory import memory_manager, privacy


def profile() -> str:
    """The user's profile for drafting: confirmed, guessed and disputed kept apart."""
    confirmed: list = []
    guesses: list = []
    disputed: list = []
    for row in memory_manager.all_entries_for_ui():
        if row["expired"] or privacy.sensitive(row["key"], row["value"]):
            continue
        name = f"{row['category']}/{row['key'].replace('_', ' ')}"
        (guesses if row["source"] == "inferred" else confirmed).append(f"- {name}: {row['value']}")
        if row["disputed"]:
            disputed.append(f"- {name}: they said “{row['value']}”, something newer suggests “{row['disputed']}”")
    parts = ["Saved about the user (only this may be stated as theirs; add no experience, skill or achievement "
             "that is not listed):\n" + ("\n".join(confirmed) or "- nothing yet")]
    if guesses:
        parts.append("Guesses, not confirmed (ask before using):\n" + "\n".join(guesses))
    if disputed:
        parts.append("Disagreements to settle:\n" + "\n".join(disputed))
    listed = [p["name"] for p in projects.all_projects()]
    if listed:
        parts.append("Projects: " + ", ".join(listed))
    open_goals = goals.all_goals()
    if open_goals:
        parts.append("Goals:\n" + "\n".join(f"- {goals.line(g)}" for g in open_goals))
    return "\n\n".join(parts)


def figures(now: datetime | None = None) -> dict:
    now = now or datetime.now()
    week = (now - timedelta(days=7)).isoformat(timespec="seconds")
    tasks = planner.items("tasks")
    today = now.date().isoformat()
    soon = (now.date() + timedelta(days=7)).isoformat()
    from core.workflows import store
    runs = [r for r in store.runs() if str(r.get("at") or "") >= week]
    commits = {}
    for project in projects.all_projects():
        try:
            folder = Repo(project.get("folder")).root
            if git.available() and git.is_repository(folder) and not git.risky_settings(folder):
                commits[project["name"]] = int(git.git(folder, "rev-list", "--count", "--since=7.days", "HEAD"))
        except (CodeError, git.GitError, ValueError, OSError):
            continue
    return {
        "done_this_week": sum(bool(t.get("done")) and t.get("done_at", "") >= week for t in tasks),
        "open": sum(not t.get("done") for t in tasks),
        "overdue": sum(not t.get("done") and bool(t.get("due")) and t["due"] < today for t in tasks),
        "due_this_week": sum(not t.get("done") and today <= t.get("due", "") <= soon for t in tasks if t.get("due")),
        "goals": [goals.line(g, now.date()) for g in goals.all_goals()],
        "workflow_runs": len(runs),
        "commits": commits,
    }


def progress(now: datetime | None = None) -> str:
    f = figures(now)
    lines = [f"Tasks: {f['done_this_week']} finished in the last 7 days, {f['open']} open, {f['overdue']} overdue, "
             f"{f['due_this_week']} due in the next 7 days.",
             f"Workflow runs in the last 7 days: {f['workflow_runs']}."]
    if f["commits"]:
        lines.append("Commits in the last 7 days: " + ", ".join(f"{n} {c}" for n, c in f["commits"].items()))
    lines.append("Goals:\n" + "\n".join(f["goals"]) if f["goals"] else "No goals are kept yet.")
    lines.append("Time spent is not tracked.")
    return "\n".join(lines)
