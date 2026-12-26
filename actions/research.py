"""Research a question in the background, then read, list or export the reports."""
from __future__ import annotations

from core import jobs
from core.documents import export
from core.research import engine, history


def handle(parameters: dict, player=None) -> str:
    action = str(parameters.get("action") or "start")
    key = str(parameters.get("report") or "")
    try:
        if action == "start":
            question = " ".join(str(parameters.get("question") or "").split())
            if not question:
                return "Say what to research."

            def work(job):
                entry = engine.research(question, job)
                counts = job.data["counts"]
                return (f"{entry['summary']}\n\n{counts['corroborated']} facts confirmed by two or more sites, "
                        f"{counts['single source']} from one site, {counts['unverified']} unconfirmed, from "
                        f"{entry['sources']} sources. Report {entry['id']} is saved.")

            return jobs.started_note(jobs.start("research", f"Research: {question}", work))
        if action == "history":
            listed = history.entries()[:15]
            return "\n".join(f"{e['id']} {e['date'][:10]} {e['question']}" for e in listed) \
                or "No research has been done yet."
        entry = history.find(key)
        if entry is None:
            return "No saved report matches that."
        if action == "show":
            show = getattr(player, "show_content", None)
            if show:
                show(f"Research: {entry['question'][:60]}", entry["report"][:4000])
            return entry["report"][:8000]
        if action == "export":
            path = export.save(entry["report"], entry["question"], parameters.get("format") or "md")
            return f"Saved: {path}"
        return f"Unknown action: {action}"
    except jobs.JobError as error:
        return str(error)
    except (OSError, ValueError) as error:
        return f"That did not work: {error}"


TOOL = {
    "name": "research",
    "description": ("Research a question properly: several web sources are read and compared, claims are checked "
                    "against quotes, and a report with verified facts, uncertain points and assumptions is saved. "
                    "Takes a minute or two and runs in the background. For one quick fact use web_search instead. "
                    "Also lists, shows and exports earlier reports."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["start", "history", "show", "export"]},
            "question": {"type": "STRING", "description": "For start: what to find out or compare"},
            "report": {"type": "STRING", "description": "For show and export: the report's id or words from its question; empty for the newest"},
            "format": {"type": "STRING", "enum": ["md", "pdf"], "description": "For export"},
        },
        "required": ["action"],
    },
    "handler": "handle",
}
