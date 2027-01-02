"""The app's clock: run workflows that are due and mention what is coming up.

It works only while the app is open. A time missed by less than six hours runs once when the
app is back; older ones are skipped, never piled up.
"""
from __future__ import annotations

import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from core import calendar, diagnostics, jobs, notifications, planner, productivity
from core.paths import USER_DATA_DIR
from core.agents import checkpoint
from core.knowledge import habits
from core.workflows import run, store

LATE = timedelta(hours=6)
TICK_SECONDS = 30
WATCH_EVERY = timedelta(minutes=10)
_watched: datetime | None = None
_watching = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None


def due_time(schedule: dict, now: datetime) -> datetime | None:
    """The latest moment at or before now when the schedule said to run."""
    hour, minute = map(int, schedule["at"].split(":"))
    for back in range(8):
        moment = (now - timedelta(days=back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if moment > now:
            continue
        if schedule["every"] == "weekday" and moment.weekday() > 4:
            continue
        if schedule["every"] == "week" and store.DAYS[moment.weekday()] != schedule["day"]:
            continue
        return moment
    return None


def run_due(now: datetime) -> list:
    started = []
    for workflow in store.all_workflows():
        if not workflow.get("enabled") or not workflow.get("schedule"):
            continue
        moment = due_time(workflow["schedule"], now)
        if moment is None or moment.isoformat(timespec="minutes") <= workflow.get("last_due", ""):
            continue
        store.set_fields(workflow["name"], last_due=moment.isoformat(timespec="minutes"))
        if now - moment > LATE:
            continue
        try:
            run.start(workflow["name"], trigger="schedule")
            started.append(workflow["name"])
        except (store.WorkflowError, jobs.JobError) as error:
            notifications.notify(f"“{workflow['name']}” did not start", str(error)[:200], now=now)
    return started


def mention(now: datetime) -> None:
    """Events about to begin, and tasks due, each said once."""
    for event in calendar.between(now, now + timedelta(minutes=15)):
        begins = datetime.fromisoformat(event["start"])
        if not event["all_day"] and begins >= now:
            notifications.notify("Coming up", f"{event['title']} at {begins:%H:%M}",
                                 key=f"event:{event['id']}:{event['start']}", now=now)
    due = [t for t in planner.open_tasks() if t.get("due") and str(t["due"])[:10] <= now.date().isoformat()]
    if due:
        notifications.notify("Tasks due", "; ".join(t["text"] for t in due[:5]), key=f"tasks:{now.date()}", now=now)


def watch_accounts(now: datetime) -> threading.Thread | None:
    """Look at connected accounts, if switched on. On its own thread: the network must not stop the clock."""
    global _watched
    options = notifications.settings()
    if not (options["enabled"] and options["watch_accounts"]) or _watched and now - _watched < WATCH_EVERY:
        return None
    if not _watching.acquire(blocking=False):
        return None
    _watched = now

    def look():
        try:
            productivity.watch(now)
        except Exception as error:
            print(f"[Workflows] watching accounts: {type(error).__name__}")
        finally:
            _watching.release()

    thread = threading.Thread(target=look, daemon=True, name="watch-accounts")
    thread.start()
    return thread


def mention_unfinished(now: datetime) -> None:
    """Runs that stopped part-way, so they can be finished."""
    running = {job.data.get("run") for job in jobs.get_manager().running()}
    for left in checkpoint.unfinished():
        if left["id"] not in running:
            notifications.notify("Unfinished work", f"{left['goal']}: {left['done']} of {left['steps']} steps done. "
                                 "Finish it in Workspace → Activity.", key=f"unfinished:{left['id']}", now=now)
            return


LOW_DISK = 1024**3


def health(now: datetime) -> None:
    """Trouble the user would otherwise find out about the hard way. Each is said once in a while."""
    try:
        free = shutil.disk_usage(USER_DATA_DIR if USER_DATA_DIR.exists() else Path.home()).free
    except OSError:
        free = LOW_DISK  # unknown is not low; the rest of the tick still runs
    if free < LOW_DISK:
        notifications.notify("Low disk space", f"{free / 2**20:.0f} MB left. Saving may start to fail.",
                             key="health:disk", now=now)
    if diagnostics.last_session_unclean:
        notifications.notify("The app did not close properly", "Workspace → System shows what was recorded.",
                             key="health:unclean", now=now)


def _backup(now: datetime) -> None:
    from core import backups
    try:
        backups.run_due(now)
    except Exception as error:  # said, not raised: the rest of the clock still runs
        notifications.notify("The scheduled backup failed", str(error), key="backup:failed", now=now)


def tick(now: datetime | None = None) -> None:
    now = now or datetime.now()
    run_due(now)
    _backup(now)
    mention(now)
    watch_accounts(now)
    mention_unfinished(now)
    health(now)
    notifications.flush(now)
    habit = habits.idle_habit()
    if habit:
        notifications.notify("You often do this", f"{habit}. Ask me to save it as a workflow.",
                             key=f"habit:{habit}", now=now)


def start(allowed=lambda: True) -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()

    def loop():
        while not _stop.wait(TICK_SECONDS):
            try:
                if allowed():
                    tick()
            except Exception as error:  # one bad entry must not stop the clock
                print(f"[Workflows] clock: {type(error).__name__}: {error}")

    _thread = threading.Thread(target=loop, daemon=True, name="workflow-clock")
    _thread.start()


def stop() -> None:
    _stop.set()
