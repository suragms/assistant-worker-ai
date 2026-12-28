"""The app's own health, error analysis, agent history and workflow improvements."""
from __future__ import annotations

from core import confirm, debugger, health, improve, observe, untrusted
from core.coding.repo import CodeError
from core.paths import LOGS_DIR
from core.providers import usage
from core.untrusted import Failed
from core.workflows.store import WorkflowError


def _log() -> str:
    try:
        text = (LOGS_DIR / "assistant_worker.log").read_text(encoding="utf-8", errors="replace")[-400_000:]
    except OSError:
        return "There is no log to read."
    groups = debugger.repeated(text)
    return "\n".join(f"{g['count']}× {g['message']} (last {g['last'] or 'unknown'})" for g in groups) \
        or "No errors are in the log."


def _ask(key: str, title: str, detail: str, work) -> str:
    def run():
        try:
            return work()
        except (improve.ImproveError, WorkflowError, OSError) as error:
            return f"Nothing was changed. {error}"

    return untrusted.AppNote(confirm.request(key, title, detail, run))


def handle(parameters: dict, player=None) -> str:
    def value(name):
        return str(parameters.get(name) or "").strip()
    action = value("action").lower()
    try:
        if action == "health":
            return health.describe()
        if action == "recover":
            return _ask("health_recover", "Repair the app's data files",
                        "Damaged data files are set aside (kept, not deleted) and half-written temporary files "
                        "are removed.", lambda: " ".join(health.recover()))
        if action == "analyse_error":
            repo = None
            if value("folder") or value("project"):
                from actions.coding import _repo
                repo = _repo(parameters)
            return debugger.report(debugger.analyse(value("text"), repo))
        if action == "app_log":
            return _log()
        if action == "history":
            return observe.describe(value("query"))
        if action == "improvements":
            return improve.report()
        if action in ("apply_improvement", "rollback"):
            name = value("name")
            if action == "apply_improvement":
                found = next((p for p in improve.proposals() if p["workflow"].casefold() == name.casefold()), None)
                if found is None:
                    return f"There is no proposed change for “{name}”."
                return _ask("improve_apply", f"Change the workflow “{name}”",
                            f"{found['why']}\n\nThe version before is kept and can be restored.",
                            lambda: improve.apply(name))
            return _ask("improve_rollback", f"Restore the earlier “{name}”", improve.versions(name),
                        lambda: improve.rollback(name))
        if action == "usage":
            return usage.describe()
        if action == "tools":
            from core import tool_catalog
            from core.action_loader import discover_actions
            from core.paths import resource_path
            return tool_catalog.describe(discover_actions(resource_path("actions"), lazy=True,
                                                          logger=lambda message: None))
    except (CodeError, WorkflowError, OSError, ValueError) as error:
        return Failed(str(error))
    return Failed("Choose health, recover, analyse_error, app_log, history, improvements, apply_improvement, "
                  "rollback, usage or tools.")


TOOL = {
    "name": "engineering",
    "description": ("This assistant's own health and performance, and help with errors. health: check its parts. "
                    "recover: repair damaged data files (asks first). analyse_error: what an error message or stack "
                    "trace shows, keeping confirmed apart from possible; give the project to point at its files. "
                    "app_log: repeated errors in this app's log. history: what agents did. improvements: recurring "
                    "failures, slow steps and proposed workflow changes. apply_improvement and rollback: change a "
                    "saved workflow, only when the user asks. usage: AI requests today. tools: each built-in tool, what it asks before and how it last ran. The AI model itself is "
                    "never retrained by any of this."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["health", "recover", "analyse_error", "app_log", "history",
                                                  "improvements", "apply_improvement", "rollback", "usage",
                                                  "tools"]},
            "text": {"type": "STRING", "description": "For analyse_error: the whole error message or stack trace"},
            "project": {"type": "STRING", "description": "For analyse_error: the saved project it came from"},
            "folder": {"type": "STRING", "description": "For analyse_error: or its folder"},
            "query": {"type": "STRING", "description": "For history: words to look for"},
            "name": {"type": "STRING", "description": "For apply_improvement and rollback: the workflow"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
