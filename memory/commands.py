"""What the user can ask to have done with what is stored about them, by voice, typing or the panel."""
from core import confirm, undo
from core.providers import history
from memory import memory_manager

_WHAT_GOES = ("Every fact I stored about you, my notes on past sessions and the last chat with OpenAI, Claude "
              "or Ollama are removed. This cannot be undone. Tasks, notes, routines and watched topics are "
              "kept. The conversation going on now still has them until the assistant reconnects.")


def forget_everything() -> str:
    """For after the user has said so with a button."""
    count = memory_manager.forget_all()
    history.clear()
    return f"Forgotten: {count} {'fact' if count == 1 else 'facts'}, the session notes and the last conversation."


def _forget_one(query: str, category: str) -> str:
    if not query.strip():
        return "Say which fact to forget."
    found = memory_manager.facts_matching(query, category if category in memory_manager.CATEGORIES else "")
    if len(found) > 1:
        return "Several facts fit, so nothing was removed. Ask which one: " + ", ".join(
            f"{cat}/{key}" for cat, key in found[:8])
    entry = memory_manager.take(*found[0]) if found else None
    if entry is None:
        return f"Nothing stored matches '{query}'."
    cat, key = found[0]

    def back():
        memory_manager.put_back(cat, key, entry)
        return f"Remembered again: {cat}/{key}"

    undo.push_undo(f"forgetting {key.replace('_', ' ')}", back)
    return f"Forgotten: {cat}/{key}. Say undo to bring it back."


def handle(action: str, query: str = "", category: str = "") -> str:
    action = str(action or "").strip().lower()
    try:
        if action == "forget":
            return _forget_one(str(query or ""), str(category or ""))
        if action == "forget_everything":  # only the button on screen can allow it
            return confirm.request("forget_memory", "Forget everything about you", _WHAT_GOES, forget_everything)
        if action == "export":
            return f"A copy of what I have stored was saved to {memory_manager.export_memory()}"
    except OSError as error:
        return f"That did not work: {error}"
    return "Say what to do: forget, forget_everything or export."
