"""Ask the user on screen and wait for the answer: for work that has to stop until then.

The question goes through core/confirm.py, so only a button can allow it.
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Callable

from core import confirm

WAIT_SECONDS = 180.0  # for another question to be answered first, and then for this one
POLL = 0.1


def ask_and_wait(title: str, detail: str, *, cancelled: Callable[[], bool] = lambda: False,
                 timeout: float = WAIT_SECONDS) -> bool:
    """True only when the user presses Allow. Declined, unanswered, cancelled or nothing to ask with: False."""
    deadline = time.monotonic() + timeout
    key = f"wait-{uuid.uuid4().hex[:12]}"
    answered = threading.Event()
    allowed: list = []

    def yes():
        allowed.append(True)
        answered.set()
        return "Allowed."

    while True:
        if cancelled() or time.monotonic() > deadline:
            return False
        if not confirm.pending_title():
            said = confirm.request(key, title, detail, yes, report=False, declined=answered.set)
            if said.startswith("[CONFIRMATION_PENDING]"):
                break
            if "already waiting" not in said:
                return False  # there is no way to ask
        time.sleep(POLL)

    while not answered.wait(POLL):
        if cancelled() or time.monotonic() > deadline:
            confirm.withdraw(key)
            return False
    return bool(allowed)
