"""Compare the ways forward on a choice, and keep what was decided."""
from __future__ import annotations

from core import decisions
from core.providers.base import ProviderError
from core.untrusted import Failed


def handle(parameters: dict) -> str:
    def value(name):
        return str(parameters.get(name) or "").strip()
    action = value("action").lower() or "list"
    try:
        if action == "analyse":
            return decisions.describe(decisions.analyse(value("question"), value("notes")))
        if action == "list":
            return "\n".join(f"{d['id']} {d['at'][:10]} {d['question']} — "
                             f"{'chose ' + d['chosen'] if d['chosen'] else 'open'}"
                             for d in decisions.history()[:20]) or "No decisions are kept yet."
        if action == "show":
            return decisions.describe(decisions.find(value("id")))
        if action == "choose":
            return f"Recorded: {decisions.choose(value('id'), value('option'))}."
        if action == "remove":
            decisions.remove(value("id"))
            return "Removed."
    except (decisions.DecisionError, ProviderError, OSError) as error:
        return Failed(str(error))
    return Failed("Choose analyse, list, show, choose or remove.")


TOOL = {
    "name": "decisions",
    "description": ("For a choice the user has to make: analyse compares options, risks and trade-offs and recommends "
                    "one, keeping confirmed facts apart from assumptions. choose records what the user decided, only "
                    "when they say so. list, show and remove are the decision history."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["analyse", "list", "show", "choose", "remove"]},
            "question": {"type": "STRING", "description": "For analyse: the choice to make"},
            "notes": {"type": "STRING", "description": "For analyse: what is known, such as earlier findings"},
            "id": {"type": "STRING"},
            "option": {"type": "STRING", "description": "For choose: the option's name"},
        },
        "required": ["action"],
    },
    "handler": handle,
}
