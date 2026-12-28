"""Help with a choice: options, trade-offs and a recommendation, kept apart from facts.

A statement is listed as a fact only when the words quoted for it are in the evidence: what
the user gave, or what the assistant already keeps. Everything else is an assumption.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from core import llm_task, safe_store, untrusted
from core.knowledge.text import quoted_in
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "decisions.json"
KEPT = 200


class DecisionError(ValueError):
    """A message the user can act on."""


def _line(text, limit: int = 300) -> str:
    return " ".join(str(text or "").split())[:limit]


def _lines(items) -> list:
    return [_line(i) for i in items if _line(i)][:8] if isinstance(items, list) else []


def history() -> list:
    """Newest first."""
    return list(reversed(safe_store.read_json(FILE, {}).get("decisions", [])))


def find(key: str) -> dict:
    found = next((d for d in history() if d["id"] == str(key).strip()), None)
    if found is None:
        raise DecisionError("There is no decision with that id. “list” shows them.")
    return found


def analyse(question: str, context: str = "", cancelled=lambda: False) -> dict:
    question = _line(question, 500)
    if not question:
        raise DecisionError("Say what has to be decided.")
    from core.knowledge import recall
    kept = [f"{h.title}: {h.text}" for h in recall.search(question, limit=6) if h.kind != "decision"]
    evidence = "\n".join([str(context or "")[:20_000], *kept]).strip()
    reply, by = llm_task.ask_json(
        (untrusted.wrap(evidence, "what is known") + "\n\n" if evidence else "") +
        f"The choice to make: {question}\n\nReturn {{\"objective\": \"...\", \"constraints\": [\"...\"], "
        '"facts": [{"claim": "...", "quote": "words copied exactly from what is known"}], '
        '"options": [{"name": "...", "for": ["..."], "against": ["..."], "risks": ["..."]}], '
        '"recommendation": {"option": "one of the names", "why": "..."}}. Give at least two real options.',
        cancelled=cancelled)
    reply = reply if isinstance(reply, dict) else {}
    options: list[dict] = [{"name": _line(o.get("name"), 80), "for": _lines(o.get("for")), "against": _lines(o.get("against")),
                "risks": _lines(o.get("risks"))}
               for o in reply.get("options") or [] if isinstance(o, dict) and _line(o.get("name"))][:6]
    if len(options) < 2:
        raise DecisionError("The AI did not give two options to compare. Say more about the choice.")
    facts, assumed = [], []
    for item in (reply.get("facts") or [])[:12]:
        if isinstance(item, dict) and _line(item.get("claim")):
            if quoted_in(str(item.get("quote") or ""), evidence):
                facts.append({"claim": _line(item["claim"]), "quote": _line(item["quote"])})
            else:
                assumed.append(_line(item["claim"]))
    advice: dict = reply.get("recommendation") or {}
    advice = advice if isinstance(advice, dict) else {}
    named = next((o["name"] for o in options if o["name"].casefold() == _line(advice.get("option")).casefold()), "")
    entry = {"id": uuid.uuid4().hex[:8], "at": datetime.now().isoformat(timespec="seconds"), "question": question,
             "objective": _line(reply.get("objective")), "constraints": _lines(reply.get("constraints")),
             "facts": facts, "assumed": assumed, "options": options,
             "recommendation": {"option": named, "why": _line(advice.get("why"))} if named else {},
             "by": by, "chosen": ""}
    safe_store.update_json(FILE, lambda data: data.update(decisions=[*data.get("decisions", []), entry][-KEPT:]))
    return entry


def choose(key: str, option: str) -> str:
    """Record what the user decided."""
    entry = find(key)
    name = next((o["name"] for o in entry["options"] if o["name"].casefold() == _line(option).casefold()), "")
    if not name:
        raise DecisionError("Choose one of: " + ", ".join(o["name"] for o in entry["options"]))
    safe_store.update_json(FILE, lambda data: [d.update(chosen=name) for d in data["decisions"]
                                               if d["id"] == entry["id"]])
    return name


def remove(key: str) -> None:
    entry = find(key)
    safe_store.update_json(FILE, lambda data: data.update(
        decisions=[d for d in data["decisions"] if d["id"] != entry["id"]]))


def describe(entry: dict) -> str:
    out = [f"Decision {entry['id']}: {entry['question']}"]
    if entry["objective"]:
        out.append(f"Objective: {entry['objective']}")
    if entry["constraints"]:
        out.append("Constraints: " + "; ".join(entry["constraints"]))
    if entry["facts"]:
        out += ["Confirmed by what is known:", *(f"- {f['claim']} (“{f['quote']}”)" for f in entry["facts"])]
    if entry["assumed"]:
        out += ["Assumed, not confirmed:", *(f"- {a}" for a in entry["assumed"])]
    for option in entry["options"]:
        out.append(f"Option: {option['name']}")
        out += [f"  {word}: {'; '.join(option[key])}" for key, word in
                (("for", "For"), ("against", "Against"), ("risks", "Risks")) if option[key]]
    advice = entry["recommendation"]
    out.append(f"Recommendation ({entry['by']}'s view, not a confirmed fact): {advice['option']} — {advice['why']}"
               if advice else "No recommendation among the listed options was given.")
    out.append(f"You chose: {entry['chosen']}" if entry["chosen"] else "Nothing is decided until you say so.")
    return "\n".join(out)
