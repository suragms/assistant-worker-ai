"""Action items and decisions out of a meeting transcript.

An item is kept only when the words the AI quotes for it are really in the transcript, and
nothing is added to the task list until the user has said yes on screen.
"""
from __future__ import annotations

from datetime import date

from core import confirm, llm_task, planner, untrusted
from core.knowledge.text import quoted_in

MAX_CHARS, MAX_ITEMS = 60_000, 30


class MeetingError(ValueError):
    """A message the user can act on."""


def _date(text) -> str:
    try:
        return date.fromisoformat(str(text)).isoformat()
    except ValueError:
        return ""


def _line(text) -> str:
    return " ".join(str(text or "").split())[:200]


def extract(transcript: str, cancelled=lambda: False) -> dict:
    transcript = str(transcript or "")[:MAX_CHARS]
    if len(transcript.split()) < 8:
        raise MeetingError("There is not enough of a transcript to work from.")
    reply, by = llm_task.ask_json(
        f"{untrusted.wrap(transcript, 'a meeting transcript')}\n\nList what was agreed to be done and what was "
        'decided: {"actions": [{"task": "...", "owner": "name or empty", "due": "YYYY-MM-DD or empty", '
        '"quote": "words copied exactly from the transcript"}], "decisions": [{"text": "...", "quote": "..."}]}. '
        "Add nothing the transcript does not say.", cancelled=cancelled)
    if not isinstance(reply, dict):
        raise MeetingError("The AI did not answer in the expected form.")
    dropped = 0

    def kept(name):
        nonlocal dropped
        for item in (reply.get(name) or [])[:MAX_ITEMS]:
            if isinstance(item, dict) and quoted_in(str(item.get("quote") or ""), transcript):
                yield item
            else:
                dropped += 1

    actions = [{"task": _line(a.get("task")), "owner": _line(a.get("owner")), "due": _date(a.get("due"))}
               for a in kept("actions") if _line(a.get("task"))]
    decisions = [_line(d.get("text")) for d in kept("decisions") if _line(d.get("text"))]
    return {"actions": actions, "decisions": decisions, "dropped": dropped, "by": by}


def _task(action: dict) -> str:
    return action["task"] + (f" ({action['owner']})" if action["owner"] else "")


def describe(found: dict) -> str:
    out = ["Action items:" if found["actions"] else "No action items were found."]
    out += [f"- {_task(a)}" + (f", by {a['due']}" if a["due"] else "") for a in found["actions"]]
    if found["decisions"]:
        out += ["Decisions:", *(f"- {d}" for d in found["decisions"])]
    if found["dropped"]:
        out.append(f"{found['dropped']} more that the AI named could not be found in the transcript, so left out.")
    return "\n".join(out)


def offer_tasks(found: dict) -> str:
    """Ask on screen whether the action items go on the task list."""
    actions = list(found["actions"])  # what is shown is what a yes adds
    if not actions:
        return "There are no action items to add."

    def add():
        for action in actions:
            planner.add_task(_task(action), action["due"])
        return f"Added {len(actions)} tasks."

    return confirm.request("meeting_tasks", "Add the meeting's action items to your tasks",
                           describe({**found, "decisions": [], "dropped": 0}), add)
