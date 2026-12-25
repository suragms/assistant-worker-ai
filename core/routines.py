"""Saved routines: a verified task, replayed with the same checks every time.

Stored locally, including any text a step types. Replay goes through run_plan, so
each step is verified again and risky steps ask for confirmation again.
"""
from __future__ import annotations


from core import safe_store
from core.paths import CONFIG_DIR

ROUTINES_FILE = CONFIG_DIR / "routines.json"
STEP_FIELDS = ("type", "target", "arguments", "reason", "expected_result", "verification", "timeout")


def step_of(action) -> dict:
    """The replayable part of an action; risk and ids are decided again at replay."""
    step = {name: getattr(action, name) for name in STEP_FIELDS}
    step["type"], step["target"] = action.type.value, action.target_str
    step["arguments"] = dict(action.arguments)
    return step


def _key(name: str) -> str:
    return " ".join(str(name).lower().split())


def load() -> dict:
    try:
        return safe_store.read_json(ROUTINES_FILE, {})
    except OSError:
        return {}


def save(name: str, steps: list) -> str:
    name = _key(name)
    if not name:
        return "Give the routine a name."
    if not steps:
        return "There is no verified task to save yet."
    if any(step["type"] == "ClickPoint" for step in steps):
        return "A task that clicks a screen point cannot be saved; the point would move."
    safe_store.update_json(ROUTINES_FILE, lambda data: data.__setitem__(name, steps))
    return f"Saved routine '{name}' with {len(steps)} step(s)."


def get(name: str) -> list | None:
    return load().get(_key(name))


def delete(name: str) -> str:
    with safe_store.lock:
        data = safe_store.read_json(ROUTINES_FILE, {})
        if data.pop(_key(name), None) is None:
            return f"There is no routine called '{name}'."
        safe_store.write_json(ROUTINES_FILE, data)
    return f"Deleted routine '{_key(name)}'."


def describe() -> str:
    names = sorted(load())
    return "Saved routines: " + ", ".join(names) + "." if names else "No routines are saved."
