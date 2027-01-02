"""What the app can see and keeps right now, and what was asked and answered lately."""
from __future__ import annotations

import re

from core import i18n
from core.paths import LOGS_DIR, USER_DATA_DIR

_AUDIT = re.compile(r"^(\S+ \S+?)[,.]?\d* .*assistant\.audit\W+(.*)$")


def permission_history(limit: int = 40) -> list:
    """Newest first: when, and the question's title with its outcome. Never its details."""
    found = []
    try:
        with (LOGS_DIR / "assistant_worker.log").open(encoding="utf-8", errors="replace") as log:
            for line in log:
                if "assistant.audit" in line:
                    when = line[:19]
                    found.append(f"{when} {line.split('assistant.audit', 1)[1].lstrip(' ]:|-').strip()}")
    except OSError:
        return []
    return found[::-1][:limit]


def state() -> str:
    from core import backups
    from core.integrations import manager
    from memory.config_manager import load_api_keys
    config = load_api_keys()
    tr = i18n.tr
    wake = tr("listening for the wake word" if config.get("wake_word_enabled") else "wake word off")
    talk = tr("push to talk" if config.get("push_to_talk_enabled") else "open microphone while a voice session is on")
    connected = [a.name for a in manager.accounts().values() if manager.connected(a.id)]
    notes = tr("on" if config.get("keep_conversation_notes", True) else "off")
    return "\n".join([
        tr("Microphone: {talk}; {wake}. Mute it with F4 in the main window.", talk=talk, wake=wake),
        tr("Screen: captured only when you share it or ask about it. Change the scope under Screen & privacy."),
        tr("Camera: opened only when you ask for it."),
        tr("Files: key files, sign-ins and browser data are refused; deleting and moving ask first."),
        tr("Memory: facts are kept until you delete them. Conversation notes: {notes}.", notes=notes),
        tr("Connected services: {names}.", names=", ".join(connected) or tr("none")),
        tr("Data: kept on this PC in {folder}. Scheduled backup: {every}.", folder=USER_DATA_DIR,
           every=tr(backups.every())),
        tr("Diagnostics: kept on this PC. Nothing is sent to the developer; there is no telemetry."),
    ])
