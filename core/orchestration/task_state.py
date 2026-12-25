"""A task, its steps, and the states a task may move through."""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

from core.agent_actions import Action, in_words


class TaskState(str, Enum):
    RUNNING = "running"
    PAUSED = "paused"
    WAITING = "waiting"          # for the user to allow a step on screen
    COMPLETED = "completed"      # nothing is left to run
    FAILED = "failed"            # a step failed or could not be verified
    STOPPED = "stopped"          # by the user, before the end
    INTERRUPTED = "interrupted"  # the app closed before the end
    CANCELLED = "cancelled"      # given up for good


class StepState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"
    VERIFIED = "verified"
    UNVERIFIED = "unverified"    # it may have happened; nothing shows that it did
    FAILED = "failed"
    SKIPPED = "skipped"          # left out on the user's word
    UNPROVEN = "unproven"        # it ran, but what was looked for was there beforehand


DONE = (StepState.VERIFIED, StepState.UNPROVEN, StepState.SKIPPED)  # nothing left to run
LIVE = (TaskState.RUNNING, TaskState.PAUSED, TaskState.WAITING)
RESUMABLE = (TaskState.FAILED, TaskState.STOPPED, TaskState.INTERRUPTED)

_ENDS = {TaskState.COMPLETED, TaskState.FAILED, TaskState.STOPPED, TaskState.INTERRUPTED, TaskState.CANCELLED}
_AFTER = {
    TaskState.RUNNING: {TaskState.PAUSED, TaskState.WAITING} | _ENDS,
    TaskState.PAUSED: {TaskState.RUNNING} | _ENDS,
    TaskState.WAITING: {TaskState.RUNNING} | _ENDS,
    **{state: {TaskState.RUNNING, TaskState.COMPLETED, TaskState.CANCELLED} for state in RESUMABLE},
    TaskState.COMPLETED: set(),
    TaskState.CANCELLED: set(),
}

_clock = threading.Lock()
_last = datetime.min


def now() -> str:
    """The time as text that sorts, later on every call (Windows clocks move in steps)."""
    global _last
    with _clock:
        _last = max(datetime.now(), _last + timedelta(microseconds=1))
        return _last.isoformat(timespec="microseconds")


@dataclass
class Step:
    payload: dict                  # the action as it was asked for
    state: StepState = StepState.PENDING
    tries: int = 0
    attempted: bool = False        # something may have reached the computer
    checked_by: str = ""
    note: str = ""
    missing: str = ""              # what the saved copy leaves out
    action: object = None          # the live action; never saved

    @property
    def label(self) -> str:
        target = " ".join(str(self.payload.get("target", "")).split())
        if len(target) > 60:
            target = target[:59] + "…"
        return f"{in_words(self.payload.get('type', ''))} {target}".strip()


@dataclass
class Task:
    id: str
    title: str
    steps: list
    state: TaskState = TaskState.RUNNING
    note: str = ""
    created: str = field(default_factory=now)
    updated: str = field(default_factory=now)
    owner: dict = field(default_factory=dict)  # the process that runs it
    question: str = ""             # the confirmation it has on screen; never saved

    @classmethod
    def new(cls, steps) -> "Task":
        steps = list(steps)
        title = steps[0].label + (f" and {len(steps) - 1} more" if len(steps) > 1 else "")
        return cls(uuid.uuid4().hex[:12], title, steps)

    def move(self, state: TaskState) -> None:
        if state is not self.state:
            if state not in _AFTER[self.state]:
                raise ValueError(f"A task that is {self.state.value} cannot become {state.value}.")
            self.state = state
        self.updated = now()

    def next_step(self) -> int:
        """The first step still to be done, or the number of steps."""
        for index, step in enumerate(self.steps):
            if step.state not in DONE:
                return index
        return len(self.steps)

    def verified(self) -> int:
        return sum(step.state is StepState.VERIFIED for step in self.steps)

    def skipped(self) -> list:
        return [number for number, step in enumerate(self.steps, 1) if step.state is StepState.SKIPPED]

    def done(self) -> int:
        """Steps that ran to the end, whether or not the check could tell."""
        return sum(step.state in (StepState.VERIFIED, StepState.UNPROVEN) for step in self.steps)

    def caveats(self) -> str:
        """What a 'finished' must not leave unsaid; empty when every step was checked."""
        def numbered(state):
            return ", ".join(str(n) for n, step in enumerate(self.steps, 1) if step.state is state)
        words = []
        if numbered(StepState.SKIPPED):
            words.append(f"Step {numbered(StepState.SKIPPED)} was skipped and not checked.")
        if numbered(StepState.UNPROVEN):
            words.append(f"Step {numbered(StepState.UNPROVEN)} ran but could not be checked: "
                         "what it looked for was already there.")
        return " ".join(words)

    def action(self, index: int):
        """The action to run, or None when the saved copy left part of it out."""
        step = self.steps[index]
        if step.action is None and not step.missing:
            try:
                step.action = Action.from_dict(step.payload)
            except (TypeError, ValueError):
                step.missing = "a readable copy of it"
        return step.action
