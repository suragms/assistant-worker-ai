"""Things the app tells the user unasked. It only tells: nothing here ever acts.

Off switch, quiet hours, a limit per hour and no repeats. What arrives during quiet hours is
kept and shown when they end.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from core import safe_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "notifications.json"
PER_HOUR = 4
REPEAT_AFTER = timedelta(hours=12)
HOUR = timedelta(hours=1)
# What a notification is about, by the start of its key. Anything else is always said.
KINDS = {"meetings": "Meetings and events about to start", "deadlines": "Tasks due", "mail": "Important mail",
         "failures": "Work that failed or stopped", "suggestions": "Suggested routines", "health": "System health"}
_KEY_KINDS = {"event": "meetings", "tasks": "deadlines", "mail": "mail", "workflow": "failures",
              "unfinished": "failures", "habit": "suggestions", "health": "health"}

# watch_accounts: look at connected mail and calendars now and then, to tell what is new. Off unless switched on.
DEFAULTS = {"enabled": True, "quiet_start": "22:00", "quiet_end": "08:00", "watch_accounts": False, "muted": []}

_sink = None


def bind(sink) -> None:
    """sink(title, text) shows one to the user."""
    global _sink
    _sink = sink


def settings() -> dict:
    return {**DEFAULTS, **safe_store.read_json(FILE, {}).get("settings", {})}


def configure(*, enabled: bool | None = None, quiet_start: str | None = None, quiet_end: str | None = None,
              watch_accounts: bool | None = None, kind: str = "", on: bool = True) -> dict:
    if kind and kind not in KINDS:
        raise ValueError(f"There is no kind of notification called {kind}.")
    changes = {}
    if enabled is not None:
        changes["enabled"] = bool(enabled)
    if watch_accounts is not None:
        changes["watch_accounts"] = bool(watch_accounts)
    for key, value in (("quiet_start", quiet_start), ("quiet_end", quiet_end)):
        if value:
            changes[key] = datetime.strptime(value.strip(), "%H:%M").strftime("%H:%M")
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        if kind:
            muted = set(data.get("settings", {}).get("muted", [])) - {kind}
            changes["muted"] = sorted(muted if on else muted | {kind})
        data["settings"] = {**data.get("settings", {}), **changes}
        safe_store.write_json(FILE, data)
    return settings()


def quiet(now: datetime, options: dict | None = None) -> bool:
    options = options or settings()
    start, end, clock = options["quiet_start"], options["quiet_end"], now.strftime("%H:%M")
    if start == end:
        return False
    return start <= clock < end if start < end else clock >= start or clock < end


def history() -> list:
    """Newest last."""
    return safe_store.read_json(FILE, {}).get("sent", [])


def _within(sent: dict, now: datetime, span: timedelta) -> bool:
    return timedelta(0) <= now - datetime.fromisoformat(sent["at"]) < span


def _deliver(title: str, text: str) -> None:
    if _sink:
        try:
            _sink(title, text)
        except Exception as error:
            print(f"[Notifications] not shown: {type(error).__name__}")


def notify(title: str, text: str, key: str = "", now: datetime | None = None) -> str:
    """delivered, held (quiet hours or too many just now), repeated or off."""
    now, key = now or datetime.now(), key or f"{title}|{text}"
    title, text = " ".join(str(title).split())[:80], str(text).strip()[:600]
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        options = {**DEFAULTS, **data.get("settings", {})}
        if not options["enabled"] or _KEY_KINDS.get(key.split(":", 1)[0]) in options["muted"]:
            return "off"
        sent = data.get("sent", [])
        if any(s["key"] == key and _within(s, now, REPEAT_AFTER) for s in sent):
            return "repeated"
        lately = sum(s["shown"] and _within(s, now, HOUR) for s in sent)
        shown = not quiet(now, options) and lately < PER_HOUR
        data["sent"] = (sent + [{"key": key, "at": now.isoformat(timespec="seconds"), "title": title, "text": text,
                                 "shown": shown}])[-100:]
        safe_store.write_json(FILE, data)
    if shown:
        _deliver(title, text)
    return "delivered" if shown else "held"


def flush(now: datetime | None = None) -> int:
    """Show what was held, as one message, once it is allowed. Returns how many."""
    now = now or datetime.now()
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        options = {**DEFAULTS, **data.get("settings", {})}
        held = [s for s in data.get("sent", []) if not s["shown"]]
        lately = sum(s["shown"] and _within(s, now, HOUR) for s in data.get("sent", []))
        if not held or not options["enabled"] or quiet(now, options) or lately >= PER_HOUR:
            return 0
        for item in held:
            item["shown"], item["at"] = True, now.isoformat(timespec="seconds")
        safe_store.write_json(FILE, data)
    if len(held) == 1:
        _deliver(held[0]["title"], held[0]["text"])
    else:
        _deliver(f"{len(held)} notifications", "\n".join(f"• {h['title']}: {h['text']}" for h in held[-8:]))
    return len(held)
