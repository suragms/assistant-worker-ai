"""Steps that exist only for workflows and agents."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from core import approvals, calendar, jobs, planner, productivity

KINDS = {"PDF": {".pdf"}, "Word": {".doc", ".docx", ".odt"}, "Spreadsheets": {".xls", ".xlsx", ".csv", ".ods"},
         "Presentations": {".ppt", ".pptx", ".odp"}, "Text": {".txt", ".md", ".rtf"}}
MOST = 100


def daily_briefing(now: datetime | None = None) -> str:
    now = now or datetime.now()
    lines = [planner.briefing(now=now)]
    events = calendar.between(now, datetime.combine(now.date(), datetime.min.time()) + timedelta(days=1))
    lines.append("Events today: " + "; ".join(map(calendar.line, events[:10])) if events else "No more events today.")
    lines += productivity.briefing_extra(now)
    failed = [j for j in jobs.get_manager().all() if j.state == "failed"][:3]
    if failed:
        lines.append("Background work that failed: " + "; ".join(j.title for j in failed))
    return "\n".join(lines)


def downloads() -> Path:
    return Path.home() / "Downloads"


def plan_moves(folder: Path) -> list:
    """(file, where it would go) for each document lying directly in the folder. Nothing is overwritten."""
    moves = []
    for item in sorted(folder.iterdir()) if folder.is_dir() else []:
        kind = next((k for k, suffixes in KINDS.items() if item.suffix.lower() in suffixes), "")
        if not kind or item.name.startswith((".", "~")) or item.is_symlink() or not item.is_file():
            continue
        target, number = folder / kind / item.name, 2
        while target.exists():
            target, number = folder / kind / f"{item.stem} ({number}){item.suffix}", number + 1
        moves.append((item, target))
    return moves[:MOST]


def organize_downloads(job) -> str:
    folder = downloads()
    moves = plan_moves(folder)
    if not moves:
        return f"No documents to sort in {folder}."
    detail = f"Move these {len(moves)} files into folders inside {folder}:\n" + \
             "\n".join(f"{a.name} → {b.parent.name}\\{b.name}" for a, b in moves)
    job.waiting(True)
    try:
        allowed = approvals.ask_and_wait("Sort downloaded documents", detail, cancelled=job.cancelled)
    finally:
        job.waiting(False)
    job.check()
    if not allowed:
        raise jobs.JobError("Not allowed on screen, so no file was moved.", "declined")
    moved, problems = [], []
    for source, target in moves:
        job.check()
        try:
            target.parent.mkdir(exist_ok=True)
            if target.exists():
                raise FileExistsError
            source.rename(target)
            moved.append(f"{source.name} → {target.parent.name}")
        except OSError:
            problems.append(source.name)
    return f"Moved {len(moved)} files:\n" + "\n".join(moved) + \
           (f"\nCould not move: {', '.join(problems)}" if problems else "")
