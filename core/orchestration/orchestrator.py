"""Keeps the record of each plan and says where it stands. AgentRuntime runs the steps."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta

from core import confirm, routines
from core.orchestration.recovery import recover, this_process
from core.orchestration.task_state import LIVE, RESUMABLE, Step, StepState, Task, TaskState, now
from core.orchestration.task_store import clean

logger = logging.getLogger("assistant.tasks")

_WORDS = {
    TaskState.RUNNING: "is running", TaskState.PAUSED: "is paused",
    TaskState.WAITING: "is waiting for you to allow a step", TaskState.COMPLETED: "is finished",
    TaskState.FAILED: "did not get through", TaskState.STOPPED: "was stopped",
    TaskState.INTERRUPTED: "was cut off when the app closed", TaskState.CANCELLED: "was cancelled",
}
_ENDS = {"completed": TaskState.COMPLETED, "finished_with_skips": TaskState.COMPLETED,
         "stopped": TaskState.STOPPED, "redirected": TaskState.STOPPED}
# What the executor's check of each kind of action looked at.
_CHECKS = {
    "DeleteFile": "the file is gone", "CreateFolder": "the folder exists", "CopyFile": "the copy matches",
    "MoveFile": "the file arrived intact", "RenameFile": "the file arrived intact",
    "Screenshot": "the picture was written", "ReadScreen": "the window was read", "ReadWindow": "the window was read",
    "FindElement": "the control was found", "OpenApplication": "the app is in front",
    "OpenURL": "the address bar shows the page", "CloseApplication": "the window closed",
    "FocusWindow": "the window is in front", "SelectItem": "the item is selected", "Copy": "the clipboard changed",
    "SetValue": "the field holds the text", "TypeText": "the field holds the text", "Paste": "the field holds the text",
}


def checked_by(action) -> str:
    kind = action.type.value
    if kind in _CHECKS:
        return _CHECKS[kind]
    if kind.startswith("Browser"):
        return "the page was checked"
    return {"element_present": "the expected control appeared", "element_absent": "the control is gone",
            "window_title": "the window title changed"}.get(action.verification, "the result was checked")


class Orchestrator:
    TRIES = 3             # one attempt and two more, only while nothing has been done
    WAITS = (0.5, 1.5)    # seconds before the second and the third
    RESUME_DAYS = 7

    def __init__(self, store=None):
        self.store = store    # None keeps the record in memory only
        self.current = None   # the task whose steps are running now
        self._tasks: dict = {}
        self._lock = threading.RLock()

    def keep(self, store) -> None:
        self.store = store

    def _save(self, task) -> None:
        if self.store:
            try:
                self.store.save(task)
            except OSError as error:  # the action matters more than the note about it
                logger.warning("The task record could not be saved: %s", error)

    # ── finding tasks ─────────────────────────────────────────────────────
    def all(self) -> list:
        with self._lock:
            if self.store:
                try:
                    for task in self.store.load():
                        self._tasks.setdefault(task.id, task)
                except OSError as error:
                    logger.warning("The task record could not be read: %s", error)
            return sorted(self._tasks.values(), key=lambda task: task.updated, reverse=True)

    def latest(self):
        return next(iter(self.all()), None)

    def _newest(self, states):
        since = (datetime.now() - timedelta(days=self.RESUME_DAYS)).isoformat()
        return next((task for task in self.all() if task.state in states and task.updated >= since), None)

    def resumable(self):
        return self._newest(RESUMABLE)

    def unfinished(self):
        return self._newest(LIVE + RESUMABLE)

    # ── what happens to a task ────────────────────────────────────────────
    def begin(self, actions) -> Task:
        task = Task.new([Step(routines.step_of(action), action=action) for action in actions])
        task.owner = this_process()
        with self._lock:
            self._tasks[task.id] = task
            self._save(task)
        return task

    def reopen(self, task) -> None:
        with self._lock:
            task.move(TaskState.RUNNING)
            task.owner, task.question = this_process(), ""
            self._tasks[task.id] = task
            self._save(task)

    def started(self, task, index: int) -> None:
        with self._lock:
            step = task.steps[index]
            step.state = StepState.RUNNING
            step.tries += 1
            task.updated = now()
            self._save(task)

    def finished(self, task, index: int, result) -> None:
        with self._lock:
            step = task.steps[index]
            step.attempted = step.attempted or result.attempted
            step.note = ""
            if result.status == "completed" and result.verified:
                step.state, step.checked_by = StepState.VERIFIED, checked_by(step.action)
            elif result.status == "completed":
                step.state, step.note = StepState.UNPROVEN, "what it looked for was there beforehand"
            elif result.status == "confirmation":
                step.state = StepState.WAITING
            elif result.status == "stopped":
                step.state = StepState.UNVERIFIED if result.attempted else StepState.PENDING
            else:
                step.state = StepState.UNVERIFIED if result.status == "unverified" else StepState.FAILED
                step.note = self._scrub(result.message, step)
            task.updated = now()
            self._save(task)

    @staticmethod
    def _scrub(message: str, step: Step) -> str:
        text = str(message or "")
        typed = str((step.payload.get("arguments") or {}).get("text") or "")
        if len(typed) >= 3:
            text = text.replace(typed, "…")
        return " ".join(clean(text).split())[:200].rstrip(".")

    def question(self, task, index: int, key: str) -> bool:
        """A step is waiting on the on-screen confirmation named `key`. False when
        it never got asked, because another question was on screen."""
        with self._lock:
            if task.state is TaskState.CANCELLED:
                confirm.withdraw(key)
                return True
            task.move(TaskState.WAITING)
            task.question = key
            self._save(task)
        heard = confirm.watch(key, allowed=lambda: self.allowed(task, index),
                              declined=lambda: self.declined(task, index))
        if heard or not confirm.pending_title():
            return True
        self.declined(task, index, "another question was already on screen")
        return False

    def allowed(self, task, index: int) -> None:
        with self._lock:
            if task.state is TaskState.WAITING:
                task.steps[index].state = StepState.RUNNING
                task.move(TaskState.RUNNING)
                task.question = ""
                self._save(task)

    def declined(self, task, index: int, why: str = "it was not allowed") -> None:
        with self._lock:
            if task.state is TaskState.WAITING:
                step = task.steps[index]
                step.state, step.note = StepState.PENDING, why
                task.move(TaskState.STOPPED)
                task.question = ""
                self._save(task)

    def withdraw(self, task) -> None:
        """Take the task's question off the screen."""
        key, task.question = task.question, ""
        if key:
            confirm.withdraw(key)
        self.declined(task, min(task.next_step(), len(task.steps) - 1))  # also when the question had run out

    def end(self, task, status: str, message: str = "") -> None:
        with self._lock:
            if task.state is TaskState.CANCELLED or status == "confirmation":  # question() has recorded that
                return
            task.move(_ENDS.get(status, TaskState.FAILED))
            task.note = message[:200]
            self._save(task)

    def pause(self, paused: bool) -> None:
        with self._lock:
            task = self.current
            if task and task.state is (TaskState.RUNNING if paused else TaskState.PAUSED):
                task.move(TaskState.PAUSED if paused else TaskState.RUNNING)
                self._save(task)

    def skip(self, task, index: int) -> None:
        with self._lock:
            step = task.steps[index]
            step.state, step.note = StepState.SKIPPED, "skipped on your word"
            task.updated = now()
            self._save(task)
        self.withdraw(task)

    def cancel(self, task) -> None:
        with self._lock:
            task.move(TaskState.CANCELLED)
            self._save(task)
        self.withdraw(task)

    def clear(self) -> None:
        with self._lock:
            self._tasks.clear()
            if self.store:
                self.store.clear()

    def describe(self, task) -> str:
        total = len(task.steps)
        words = (f"'{task.title}' {_WORDS[task.state]}. {task.verified()} of {total} "
                 f"step{'s' if total != 1 else ''} verified.")
        if task.caveats():
            words += f" {task.caveats()}"
        index = task.next_step()
        if index < total and task.state not in (TaskState.COMPLETED, TaskState.CANCELLED):
            step = task.steps[index]
            if task.state in (TaskState.RUNNING, TaskState.PAUSED):
                words += f" It is on step {index + 1}, {step.label}."
            else:
                happened = "may already have happened" if step.attempted else "has not run"
                words += f" Step {index + 1}, {step.label}, {happened}" + (f": {step.note}" if step.note else "") + "."
        if task.state in RESUMABLE:
            words += " Say 'resume task', 'skip that step' or 'cancel task'."
        return words


def pick_up(tasks: Orchestrator, store) -> str:
    """Start keeping the record, and say what was left unfinished, if anything."""
    tasks.keep(store)
    try:
        found = recover(store)
    except OSError as error:
        logger.warning("The task record could not be read: %s", error)
        return ""
    return "Not finished last time: " + tasks.describe(found[0]) if found else ""
