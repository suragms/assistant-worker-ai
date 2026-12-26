"""What every chat provider is told about now and about the user."""
from __future__ import annotations

from datetime import datetime


def build(config: dict, memory: dict, now: datetime | None = None, query: str = "") -> str:
    from memory.memory_manager import format_memory_for_prompt
    now = now or datetime.now()
    parts = [f"It is {now:%A, %d %B %Y, %H:%M} on the user's PC. Work out dates such as \"tomorrow\" from this."]
    name = str(config.get("user_name") or "").strip()
    if name:
        parts.append(f"The user's name is {name}.")
    known = format_memory_for_prompt(memory)
    if known:
        parts.append(known.strip())
    from core import feedback
    wanted = feedback.for_prompt()
    if wanted:
        parts.append(wanted)
    from core.knowledge import context as going_on
    state = going_on.build(query, now)
    if state:
        parts.append(state)
    parts.append("When the user shares a lasting fact or preference, keep it with save_memory.")
    return "\n\n".join(parts)
