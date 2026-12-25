"""What was not finished when the app closed. Nothing is run here."""
from __future__ import annotations

import os

import psutil

from core.orchestration.task_state import LIVE, StepState, TaskState


def this_process() -> dict:
    return {"pid": os.getpid(), "since": psutil.Process().create_time()}


def _alive(owner: dict) -> bool:
    try:
        return abs(psutil.Process(int(owner["pid"])).create_time() - float(owner["since"])) < 1
    except (KeyError, TypeError, ValueError, psutil.Error):
        return False


def recover(store) -> list:
    """Mark the unfinished tasks of processes that are gone as interrupted; newest first."""
    found = []
    for task in store.load():
        if task.state not in LIVE or _alive(task.owner):
            continue
        for step in task.steps:
            if step.state is StepState.RUNNING:
                step.state, step.attempted = StepState.UNVERIFIED, True
                step.note = "the app closed while it was running"
            elif step.state is StepState.WAITING:
                step.state = StepState.PENDING
        last_active = task.updated
        task.move(TaskState.INTERRUPTED)
        task.updated = last_active
        store.save(task)
        found.append(task)
    return found
