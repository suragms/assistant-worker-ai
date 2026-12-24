"""The last conversation with a chat provider, kept as plain text on this PC.

Only what was said is kept: tool results, pictures and provider-specific blocks are
not. It is reused only with the provider, server and model it was held with, so a
local Ollama chat is never handed to a cloud service.
"""
from __future__ import annotations

import json
import os
import threading

from core.paths import USER_MEMORY_DIR

HISTORY_FILE = USER_MEMORY_DIR / "chat_history.json"
MAX_TURNS = 10
MAX_CHARS = 4000

epoch = 0  # grows on every clear, so a request in progress cannot bring the chat back
_lock = threading.Lock()


def key_of(provider) -> list:
    return [type(provider).__name__, getattr(provider, "url", ""), provider.model]


def load(key: list) -> list:
    """Past [user, assistant] pairs for this provider, oldest first."""
    with _lock:
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
    if not isinstance(data, dict) or data.get("provider") != key or not isinstance(data.get("turns"), list):
        return []
    return [turn for turn in data["turns"] if isinstance(turn, list) and len(turn) == 2
            and all(isinstance(text, str) and text.strip() for text in turn)][-MAX_TURNS:]


def save(key: list, turns: list, seen_epoch: int) -> None:
    """Store the newest turns, unless the user cleared the history meanwhile."""
    turns = [[text[:MAX_CHARS] for text in turn] for turn in turns[-MAX_TURNS:]]
    with _lock:
        if seen_epoch != epoch:
            return
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = HISTORY_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps({"provider": key, "turns": turns}, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, HISTORY_FILE)


def clear() -> str:
    global epoch
    with _lock:
        epoch += 1
        try:
            HISTORY_FILE.unlink(missing_ok=True)
        except OSError as exc:
            return f"The conversation history could not be deleted: {exc}"
    return "Conversation history cleared. Saved facts, tasks and notes were kept."


def is_clear_command(text: str) -> bool:
    command = " ".join(text.lower().strip().rstrip(".!?").split())
    return command in ("clear conversation history", "clear chat history", "clear the conversation history",
                       "delete conversation history", "forget this conversation", "clear history")
