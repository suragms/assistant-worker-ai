"""How much each AI service was asked: counts only, by day. No prices: they change.

Tokens are what the service itself reports. A reply without a report is counted as
`uncounted`, and live voice conversation is not counted at all.
"""
from __future__ import annotations

from datetime import date

from core import safe_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "usage.json"
DAYS = 30


def _add(provider: str, **amounts) -> None:
    try:
        with safe_store.lock:
            days = safe_store.read_json(FILE, {}).get("days", {})
            row = days.setdefault(date.today().isoformat(), {}).setdefault(
                provider, {"requests": 0, "failures": 0, "input": 0, "output": 0, "uncounted": 0})
            for name, amount in amounts.items():
                row[name] += amount
            safe_store.write_json(FILE, {"days": dict(sorted(days.items())[-DAYS:])})
    except (OSError, ValueError, TypeError, KeyError):
        pass  # counting must not stop an answer


def record(provider: str, reported: dict | None) -> None:
    reported = reported if isinstance(reported, dict) else {}
    found = [next((reported[n] for n in names if isinstance(reported.get(n), int)), None)
             for names in (("input_tokens", "prompt_tokens", "prompt_eval_count", "prompt_token_count"),
                           ("output_tokens", "completion_tokens", "eval_count", "candidates_token_count"))]
    _add(provider, requests=1, input=found[0] or 0, output=found[1] or 0, uncounted=int(found == [None, None]))


def failed(provider: str) -> None:
    _add(provider, failures=1)


def today() -> dict:
    return safe_store.read_json(FILE, {}).get("days", {}).get(date.today().isoformat(), {})


def clear() -> None:
    with safe_store.lock:
        FILE.unlink(missing_ok=True)
