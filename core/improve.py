"""Improvements worked out from the run records: found by counting, applied only on the user's yes.

The only change made here is to a saved workflow, and the version before it is kept. Nothing about
the AI model changes.
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from core import observe, safe_store
from core.agents import registry
from core.paths import USER_DATA_DIR
from core.workflows import store

FILE = USER_DATA_DIR / "workflow_versions.json"
ENOUGH = 3  # fewer runs than this say nothing
FAILING, SLOW_SECONDS, KEPT = 0.5, 60.0, 10


class ImproveError(ValueError):
    """A sentence for the user."""


def findings() -> list:
    found = []
    for tool, row in observe.summary().items():
        total = row["done"] + row["failed"]
        if total >= ENOUGH and row["failed"] / total >= FAILING:
            code = max(row["codes"], key=row["codes"].get) if row["codes"] else "no code"
            found.append(f"{tool} failed {row['failed']} of {total} times, mostly: {code}.")
        if total >= ENOUGH and row["median"] >= SLOW_SECONDS:
            found.append(f"{tool} is slow: half of its {total} runs took over {row['median']:g} s.")
        if total >= ENOUGH and row["retries"] >= total:
            found.append(f"{tool} often needs another try ({row['retries']} retries in {total} runs).")
    return found


def _duplicates(steps: list) -> list:
    """Ids of steps that look again at what was already looked at, with nothing changed in between
    and nothing using the answer. A repeated change (volume up twice) is meant."""
    used = {n for s in steps for n in s.get("needs") or []}
    used |= set(re.findall(r"\{\{\s*(s\d+)\s*\}\}", json.dumps([s["parameters"] for s in steps])))
    seen: set = set()
    extra = []
    for step in steps:
        same = json.dumps([step["tool"], step["parameters"]], sort_keys=True)
        if not registry.read_only(step["tool"], step["parameters"]):
            seen.clear()  # after a change, looking again is not a repeat
            continue
        if same in seen and step["id"] not in used:
            extra.append(step["id"])
        seen.add(same)
    return extra


def proposals() -> list:
    """{"workflow", "remove", "why"} for each saved workflow that repeats itself."""
    out = []
    for workflow in store.all_workflows():
        extra = _duplicates(workflow["steps"])
        if extra:
            out.append({"workflow": workflow["name"], "remove": extra,
                        "why": f"Step {', '.join(extra)} repeats an earlier step and nothing names its result."})
    return out


def _history(name: str) -> list:
    return safe_store.read_json(FILE, {}).get(name.casefold(), [])


def _keep(name: str, history: list) -> None:
    safe_store.update_json(FILE, lambda data: data.update({name.casefold(): history[-KEPT:]}))


def keep(name: str, steps: list, why: str) -> None:
    """Remember `steps` as the version before the change now being made, so it can be put back."""
    _keep(name, [*_history(name), {"at": datetime.now().isoformat(timespec="seconds"), "after": observe.last(),
                                   "steps": steps, "why": why}])


def _write(name: str, steps: list) -> None:
    store.set_fields(name, steps=store.checked_steps(steps))


def apply(name: str) -> str:
    """For after the user said yes."""
    with safe_store.lock:
        proposal = next((p for p in proposals() if p["workflow"].casefold() == name.casefold()), None)
        if proposal is None:
            raise ImproveError(f"There is no proposed change for “{name}”.")
        before = store.find(name)["steps"]
        kept = [s for s in before if s["id"] not in proposal["remove"]]
        renumber = {s["id"]: f"s{i}" for i, s in enumerate(kept, 1)}
        text = json.dumps(kept)
        text = re.sub(r"\{\{\s*(s\d+)\s*\}\}", lambda m: "{{" + renumber.get(m[1], m[1]) + "}}", text)
        after = [{**s, "id": renumber[s["id"]], "needs": [renumber.get(n, n) for n in s.get("needs") or []]}
                 for s in json.loads(text)]
        _write(name, after)
        keep(name, before, proposal["why"])
    return f"Changed “{name}”. “Roll back” restores the version before."


def rollback(name: str) -> str:
    with safe_store.lock:
        history = _history(name)
        if not history:
            raise ImproveError(f"There is no earlier version of “{name}”.")
        _write(name, history[-1]["steps"])
        _keep(name, history[:-1])
    return f"“{name}” is back to the version from before {history[-1]['at'][:10]}."


def changed(name: str) -> bool:
    """Whether there is an earlier version to go back to."""
    return bool(_history(name))


def versions(name: str) -> str:
    history = _history(name)
    lines = [f"Until {v['at'][:16].replace('T', ' ')}: {len(v['steps'])} steps. Changed because: {v['why']}"
             for v in history]
    return "\n".join([*lines, f"Now: version {len(history) + 1}."])


def _rate(found: list) -> tuple:
    done = sum(e["status"] == "done" for e in found)
    total = sum(e["status"] in ("done", "failed") for e in found)
    seconds = sorted(e["seconds"] for e in found)
    return total, (done / total if total else 0.0), (seconds[len(seconds) // 2] if seconds else 0.0)


def regressions() -> list:
    """Workflows that succeed less often, or take over half as long again, since their last change."""
    found = []
    for workflow in store.all_workflows():
        history = _history(workflow["name"])
        if not history:
            continue
        changed = history[-1]["after"]
        runs = list(reversed(observe.entries()))
        runs = [e for e in runs if e["run"].casefold() == workflow["name"].casefold()]
        before, after = _rate([e for e in runs if e.get("n", 0) <= changed]), _rate([e for e in runs if e.get("n", 0) > changed])
        if before[0] < ENOUGH or after[0] < ENOUGH:
            continue
        worse = after[1] < before[1] - 0.2 or (before[2] > 1 and after[2] > before[2] * 1.5)
        if worse:
            found.append(f"“{workflow['name']}” is worse since its change: {before[1]:.0%} → {after[1]:.0%} of steps "
                         f"done, {before[2]:g} → {after[2]:g} s. Consider rolling it back.")
    return found


def report() -> str:
    lines = [*findings(), *regressions()]
    lines += [f"Proposal for “{p['workflow']}”: {p['why']}" for p in proposals()]
    return "\n".join(lines) or "Nothing stands out in the recorded runs. More runs may show more."
