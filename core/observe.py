"""What each agent step did: names, outcome and time. Never what was asked or what came back."""
from __future__ import annotations

import contextlib
import contextvars
import statistics
from datetime import datetime

from core import safe_store
from core.app_logging import redact
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "observations.json"
KEPT = 2000
KEPT_CHAT = 500  # of those, at most this many are single requests, so workflow history is not pushed out


def record(*, run: str, agent: str, tool: str, operation: str, status: str, code: str, seconds: float,
           tries: int = 1) -> None:
    """`run` is a saved workflow's name, or "plan" for a one-off goal."""
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "run": redact(run)[:80], "agent": agent[:30],
             "tool": tool[:40], "operation": operation[:40], "status": status, "code": code[:40],
             "seconds": round(float(seconds), 3), "tries": int(tries)}
    try:
        with safe_store.lock:
            steps = safe_store.read_json(FILE, {}).get("steps", [])
            entry["n"] = steps[-1].get("n", len(steps)) + 1 if steps else 1  # order of events; clock times can tie
            steps = [*steps, entry]
            extra = sum(e.get("run") == "chat" for e in steps) - KEPT_CHAT
            if extra > 0:
                kept = []
                for old in steps:
                    if extra > 0 and old.get("run") == "chat":
                        extra -= 1
                    else:
                        kept.append(old)
                steps = kept
            safe_store.write_json(FILE, {"steps": steps[-KEPT:]})
    except (OSError, ValueError, TypeError, KeyError):
        pass  # watching must not stop the work


_PLANNED: contextvars.ContextVar = contextvars.ContextVar("planned", default=False)


@contextlib.contextmanager
def in_plan():
    """While a plan step runs, the step is what gets recorded, not the tool call inside it."""
    token = _PLANNED.set(True)
    try:
        yield
    finally:
        _PLANNED.reset(token)


def planned() -> bool:
    return _PLANNED.get()


def direct(tool: str, operation: str, status: str, code: str, seconds: float) -> None:
    """A tool used outside a plan. An operation that is not a plain word could be content."""
    operation = operation if operation.replace("_", "").isalnum() and len(operation) <= 40 else ""
    record(run="chat", agent="", tool=tool, operation=operation, status=status, code=code, seconds=seconds)


def entries(query: str = "", limit: int = 0) -> list:
    """Newest first; with a query, those that mention it anywhere."""
    found = list(reversed(safe_store.read_json(FILE, {}).get("steps", [])))
    words = query.casefold().split()
    found = [e for e in found if all(w in " ".join(map(str, e.values())).casefold() for w in words)]
    return found[:limit] if limit else found


def last() -> int:
    """The number of the newest record, 0 when there is none."""
    found = entries(limit=1)
    return found[0].get("n", 0) if found else 0


def summary(found: list | None = None) -> dict:
    """tool -> done, failed, retries and median seconds."""
    out: dict = {}
    for entry in entries() if found is None else found:
        row = out.setdefault(entry["tool"], {"done": 0, "failed": 0, "retries": 0, "times": [], "codes": {}})
        if entry["status"] in ("done", "failed"):
            row[entry["status"]] += 1
            row["times"].append(entry["seconds"])
        row["retries"] += entry["tries"] - 1
        if entry["code"]:
            row["codes"][entry["code"]] = row["codes"].get(entry["code"], 0) + 1
    for row in out.values():
        row["median"] = round(statistics.median(row.pop("times") or [0]), 2)
    return out


def describe(query: str = "", limit: int = 20) -> str:
    lines = [f"{e['at'][5:16].replace('T', ' ')} " + " · ".join(filter(None, (e["run"], e["agent"], e["tool"]))) + f": {e['status']}"
             + (f" ({e['code']})" if e["code"] else "") + f", {e['seconds']:g} s"
             + (f", {e['tries']} tries" if e["tries"] > 1 else "") for e in entries(query, limit)]
    return "\n".join(lines) or "No agent step has been recorded that matches."
