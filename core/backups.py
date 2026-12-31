"""Manual and scheduled backups, and a look inside one before restoring it."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from core import data_control, safe_store
from core.paths import USER_DATA_DIR

FOLDER = USER_DATA_DIR / "backups"
STATE = USER_DATA_DIR / "backup_state.json"
EVERY = {"off": None, "day": timedelta(days=1), "week": timedelta(weeks=1)}
KEPT = 7


def make(folder: Path | None = None) -> Path:
    """A new encrypted backup, read back at once to be sure it can be."""
    path = data_control.backup(folder or FOLDER)
    data_control.read_backup(path)
    return path


def preview(path) -> str:
    data = data_control.read_backup(path)
    counted = []
    for name, value in sorted(data.items()):
        sizes = [len(v) for v in value.values() if isinstance(v, (list, dict))]
        counted.append(f"{name}: {sum(sizes) if sizes else len(value)}")
    return (f"{Path(path).name} can be read. Restoring it replaces these (entries in each):\n"
            + "\n".join(counted) + "\nAPI keys are not in a backup, and the ones saved now stay.")


def every() -> str:
    return safe_store.read_json(STATE, {}).get("every", "off")


def set_every(value: str) -> None:
    if value not in EVERY:
        raise data_control.DataError("Choose off, day or week.")
    safe_store.update_json(STATE, lambda data: data.update(every=value))


def run_due(now: datetime | None = None) -> Path | None:
    """For the clock. Makes a backup when one is due and drops the oldest beyond KEPT."""
    now = now or datetime.now()
    state = safe_store.read_json(STATE, {})
    wait = EVERY.get(state.get("every", "off"))
    if wait is None or (state.get("last") and now - datetime.fromisoformat(state["last"]) < wait):
        return None
    path = make()
    safe_store.update_json(STATE, lambda data: data.update(last=now.isoformat(timespec="seconds")))
    made = sorted(FOLDER.glob(f"AssistantWorker-backup-*{data_control.BACKUP_SUFFIX}"),
                  key=lambda p: p.stat().st_mtime_ns)
    for old in made[:-KEPT]:
        old.unlink(missing_ok=True)
    return path
