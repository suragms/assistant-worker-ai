"""One description of every built-in tool, made from what the app itself goes by.

Nothing here is written by hand per tool: the input comes from the tool's own declaration,
what asks first from the permission rules, and the time limit from the gate that applies it.
The output of every tool is text; a failure is marked as one (core.untrusted.Failed).
"""
from __future__ import annotations

import re

from core import legacy_policy, observe
from core.agents import registry as agents


def _operations(schema: dict) -> list:
    for key in ("action", "mode"):
        found = schema.get("properties", {}).get(key)
        if found:
            if found.get("enum"):
                return list(found["enum"])
            listed = re.split(r"\(|\.", found.get("description", ""))[0]
            return [w for w in (part.strip() for part in listed.split("|")) if re.fullmatch(r"\w+", w)]
    return []


def _asks(name: str, operations: list) -> list:
    if name == "services":
        return ["any change to a connected account"]
    out = []
    for operation in operations or [""]:
        try:
            if legacy_policy._reasons_to_ask(name, operation, {}) is not None:
                out.append(operation or "every use")
        except (ImportError, OSError, ValueError, TypeError, KeyError):
            out.append(operation or "every use")  # what cannot be judged is listed as asking
    return out


def catalogue(registry) -> list:
    last: dict = {}
    for entry in observe.entries():  # newest first
        last.setdefault(entry["tool"], entry["status"])
    out = []
    for declared in sorted(registry.get_tool_declarations(), key=lambda d: d["name"]):
        name, schema = declared["name"], declared["parameters"]
        operations = _operations(schema)
        asks = _asks(name, operations)
        reads = all(agents.read_only(name, {"action": op, "mode": op}) for op in operations or [""])
        limits = [legacy_policy.time_limit(name, {"action": op, "mode": op}) for op in operations or [""]]
        out.append({
            "name": name, "description": declared["description"], "input": schema, "output": "text",
            "operations": operations, "asks": asks,
            "risk": "reads only" if reads else "changes, some ask first" if asks else "changes",
            "agents": [a.name for a in agents.AGENTS.values() if name in a.tools],
            "time_limit": max((n for n in limits if n), default=None),
            "last_run": last.get(name, "not used yet"),
        })
    return out


def describe(registry) -> str:
    lines = []
    for tool in catalogue(registry):
        lines.append(f"{tool['name']}: {tool['risk']}; last run: {tool['last_run']}"
                     + (f"; asks before: {', '.join(tool['asks'])}" if tool["asks"] else "")
                     + (f"; reads stop after {tool['time_limit']} s" if tool["time_limit"] else ""))
    lines.append("A tool may also ask by itself, as coding does before it runs tests.")
    return "\n".join(lines)
