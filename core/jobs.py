"""Long work in the background: research, code changes, agent plans and workflows.

Each job runs on a thread of its own, says what it is doing, can be cancelled at once, and
ends done, failed or cancelled. Work made of steps can also be paused between two of them. A failure carries a code and a message fit to show.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from core import safe_store
from core.llm_task import Cancelled
from core.providers.base import ProviderError

logger = logging.getLogger("assistant.jobs")

RUNNING, WAITING, PAUSED, DONE, FAILED, CANCELLED = "running", "waiting", "paused", "done", "failed", "cancelled"
ENDED = (DONE, FAILED, CANCELLED)
MAX_STEPS = 200
KEPT = 100


class JobError(Exception):
    """Why a job did not get through, in words for the user."""

    def __init__(self, message: str, code: str = "failed"):
        super().__init__(message)
        self.code = code


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Job:
    kind: str
    title: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    state: str = RUNNING
    steps: list = field(default_factory=list)  # (time, what happened)
    result: str = ""
    error: dict | None = None
    data: dict = field(default_factory=dict)  # the structured outcome, for the window
    created: str = field(default_factory=_now)
    finished: str = ""

    def __post_init__(self):
        self.stop = threading.Event()
        self.ended = threading.Event()
        self.go = threading.Event()  # cleared while paused
        self.go.set()
        self.pausable = False  # set by work that calls hold()
        self._manager = None
        self.work: Callable | None = None

    def cancelled(self) -> bool:
        return self.stop.is_set()

    def check(self) -> None:
        if self.stop.is_set():
            raise Cancelled()

    def progress(self, text: str) -> None:
        self.check()
        self.steps = [*self.steps, (_now(), " ".join(str(text).split())[:300])][-MAX_STEPS:]
        if self._manager:
            self._manager.tell(self, "progress")

    def hold(self) -> None:
        """Between two steps: stay here while the user has paused the job."""
        self.check()
        if self.go.is_set():
            return
        self._state(PAUSED)
        while not self.go.wait(0.1):
            self.check()
        self.check()
        self._state(RUNNING)

    def _state(self, state: str) -> None:
        self.state = state
        if self._manager:
            self._manager.tell(self, "progress")

    def waiting(self, on: bool) -> None:
        """While the user has a question to answer."""
        if self.state not in ENDED:
            self._state(WAITING if on else RUNNING)


class JobManager:
    def __init__(self, path=None, max_running: int = 2):
        self.path, self.max_running = path, max_running
        self._jobs: dict = {}
        self._listeners: list = []
        self._lock = threading.RLock()
        self._closing = False

    def subscribe(self, listener: Callable) -> None:
        """`listener(job, event)` hears "started", "progress" and "finished", on any thread."""
        self._listeners.append(listener)

    def unsubscribe(self, listener: Callable) -> None:
        if listener in self._listeners:
            self._listeners.remove(listener)

    def tell(self, job: Job, event: str) -> None:
        for listener in tuple(self._listeners):
            try:
                listener(job, event)
            except Exception:  # showing a job must never break it
                logger.exception("A job listener failed")

    def start(self, kind: str, title: str, work: Callable[[Job], str], data: dict | None = None) -> Job:
        """Run `work(job)` in the background. What it returns is the job's result."""
        with self._lock:
            if self._closing:
                raise JobError("The app is closing.", "closing")
            if len(self.running()) >= self.max_running:
                raise JobError("Too many tasks are running. Wait for one to finish, or cancel it.", "busy")
            job = Job(kind, " ".join(str(title).split())[:160])
            job._manager, job.work = self, work
            job.data.update(data or {})
            self._jobs[job.id] = job
        self.tell(job, "started")
        threading.Thread(target=self._run, args=(job, work), daemon=True, name=f"job-{job.id}").start()
        return job

    def _run(self, job: Job, work) -> None:
        try:
            job.result = str(work(job) or "Done.")
            job.check()
            job.state = DONE
        except Cancelled:
            job.state = CANCELLED
        except JobError as error:
            job.state, job.error = FAILED, {"code": error.code, "message": str(error)}
        except ProviderError as error:
            job.state, job.error = FAILED, {"code": f"provider_{error.kind}", "message": str(error)}
        except Exception as error:
            logger.exception("Job %s failed", job.id)
            job.state = FAILED
            job.error = {"code": "error", "message": f"It stopped on an internal problem ({type(error).__name__})."}
        job.finished = _now()
        self._remember(job)
        job.ended.set()
        self.tell(job, "finished")

    def get(self, job_id: str):
        return self._jobs.get(str(job_id or "").strip())

    def all(self) -> list:
        """Newest first."""
        with self._lock:
            return sorted(self._jobs.values(), key=lambda job: job.created, reverse=True)

    def running(self) -> list:
        return [job for job in self.all() if job.state not in ENDED]

    def retry(self, job_id: str) -> Job:
        """Run a task that failed or was stopped again, from the start. It asks its questions again."""
        job = self.get(job_id)
        if job is None or job.state not in (FAILED, CANCELLED):
            raise JobError("Only a task that failed or was stopped can be tried again.", "not_retryable")
        return self.start(job.kind, job.title, job.work, {"attempt": job.data.get("attempt", 1) + 1})

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job is None or job.state in ENDED:
            return False
        job.stop.set()
        return True

    def pause(self, job_id: str) -> bool:
        """Takes effect before the job's next step."""
        job = self.get(job_id)
        if job is None or job.state in ENDED or not job.pausable:
            return False
        job.go.clear()
        return True

    def resume(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job is None or job.state in ENDED or job.go.is_set():
            return False
        job.go.set()
        return True

    def cancel_all(self) -> int:
        return sum(self.cancel(job.id) for job in self.running())

    def shutdown(self, timeout: float = 5.0) -> int:
        """Stop all work and give the step in hand time to record what it did. Returns how many
        had still not ended; an unfinished plan stays on disk and can be finished later."""
        with self._lock:
            self._closing = True
            left = self.running()
        for job in left:
            job.stop.set()
        deadline = time.monotonic() + timeout
        for job in left:
            job.ended.wait(max(0.0, deadline - time.monotonic()))
        return sum(not job.ended.is_set() for job in left)

    def history(self) -> list:
        """Finished jobs of this and earlier sessions: what, when and how it ended. No content."""
        if not self.path:
            return []
        try:
            return safe_store.read_json(self.path, {}).get("jobs", [])
        except OSError:
            return []

    def _remember(self, job: Job) -> None:
        if not self.path:
            return
        entry = {"id": job.id, "kind": job.kind, "title": job.title, "state": job.state,
                 "created": job.created, "finished": job.finished,
                 "error": (job.error or {}).get("message", "")[:200]}
        try:
            safe_store.update_json(self.path, lambda data: data.update(
                jobs=[*data.get("jobs", []), entry][-KEPT:]))
        except OSError as error:
            logger.warning("The job record could not be saved: %s", error)

    def describe(self) -> str:
        """What is running and what ended lately, for the model."""
        jobs = self.all()[:8]
        if not jobs:
            return "No background tasks in this session."
        lines = []
        for job in jobs:
            last = job.steps[-1][1] if job.steps and job.state not in ENDED else ""
            why = (job.error or {}).get("message", "")
            lines.append(f"{job.id} {job.title}: {job.state}" + (f" ({last or why})" if last or why else ""))
        return "\n".join(lines)


_manager: JobManager | None = None
_manager_lock = threading.Lock()


def get_manager() -> JobManager:
    global _manager
    with _manager_lock:
        if _manager is None:
            from core.paths import USER_DATA_DIR
            from core.resource_governor import PerformanceMode, get_resource_governor
            eco = get_resource_governor().hardware_tier == PerformanceMode.ECO
            _manager = JobManager(USER_DATA_DIR / "jobs.json", max_running=1 if eco else 2)
        return _manager


def start(kind: str, title: str, work) -> Job:
    return get_manager().start(kind, title, work)


def started_note(job: Job) -> str:
    """What the model is told when a tool only started the work."""
    return (f"Started in the background as task {job.id}: {job.title}. It is not finished. "
            "Tell the user it has started; the app reports when it ends.")
