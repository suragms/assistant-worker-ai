"""Runs that did not finish, so that the rest of one can be done later, also after a crash.

What the steps found can be private, so each run is stored encrypted, goes away when it has
finished, and is forgotten after a week.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from datetime import datetime

from core import safe_store, secret_store
from core.agents import registry
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "unfinished_runs.json"
KEEP_SECONDS = 7 * 24 * 3600
KEPT = 20
OUTPUT_CHARS = 6000
_now = time.time


def _fresh(data: dict) -> dict:
    return {key: entry for key, entry in data.get("runs", {}).items() if _now() - entry.get("at", 0) < KEEP_SECONDS}


def save(run_id: str, goal: str, steps: list) -> None:
    body = {"goal": goal, "steps": [{**asdict(s), "output": s.output[:OUTPUT_CHARS]} for s in steps]}
    entry = {"at": _now(), "body": secret_store.protect(json.dumps(body))}

    def change(data):
        runs = {**_fresh(data), run_id: entry}
        data["runs"] = dict(sorted(runs.items(), key=lambda item: item[1]["at"])[-KEPT:])

    try:
        safe_store.update_json(FILE, change)
    except (OSError, ValueError):
        pass  # recovery is a help, not a condition for doing the work


def forget(run_id: str) -> None:
    try:
        safe_store.update_json(FILE, lambda data: data.update(
            runs={k: v for k, v in _fresh(data).items() if k != run_id}))
    except (OSError, ValueError):
        pass


def load(run_id: str) -> dict | None:
    """{"goal", "steps", "at"}, or None when there is no such run or it cannot be read."""
    try:
        entry = _fresh(safe_store.read_json(FILE, {})).get(str(run_id or "").strip())
        if not entry:
            return None
        return {**json.loads(secret_store.reveal(entry["body"])), "at": entry["at"]}
    except (OSError, ValueError, KeyError):
        return None


def unfinished() -> list:
    """Newest first: id, goal, when, and what became of its steps."""
    try:
        ids = sorted(_fresh(safe_store.read_json(FILE, {})).items(), key=lambda item: item[1]["at"], reverse=True)
    except (OSError, ValueError):
        return []
    found = []
    for run_id, _ in ids:
        run = load(run_id)
        if run:
            done = sum(s["status"] == "done" for s in run["steps"])
            found.append({"id": run_id, "goal": run["goal"], "done": done, "steps": len(run["steps"]),
                          "when": datetime.fromtimestamp(run["at"]).strftime("%d %b %H:%M")})
    return found


def restore(run_id: str) -> list:
    """The steps to run it again: what finished stays, the rest waits.

    A change that was cut off, or whose outcome is unknown, is left as it is: doing it again
    could do it twice."""
    run = load(run_id)
    if run is None:
        return []
    for step in run["steps"]:
        if step["status"] == "done" and step["tool"] != "approval":
            continue
        cut_off = step["status"] == "running" and not registry.read_only(step["tool"], step["parameters"])
        if cut_off or (step.get("error") or {}).get("code") == "unknown_outcome":
            step["status"], step["error"] = "failed", {
                "code": "unknown_outcome",
                "message": "It may or may not have happened. Check, and ask again if it did not."}
        else:
            step.update(status="waiting", error=None, output="")
    return run["steps"]
