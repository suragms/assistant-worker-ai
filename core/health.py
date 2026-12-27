"""Whether the app's parts work: a status, what it means and what to do, with a short history.

Checking changes nothing. `recover` does the two things that cannot lose anything: it sets a
damaged data file aside and removes half-written temporary files.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime

from core import safe_store
from core.app_logging import redact
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "health.json"
DATA_DIR = USER_DATA_DIR
KEPT = 50
_OLD = 3600  # a temporary file this old belongs to no write still running


def _result(status: str, detail: str, category: str = "", advice: str = "") -> dict:
    return {"status": status, "detail": detail, "category": category, "advice": advice}


def _provider() -> dict:
    from core.providers import current_provider
    from memory.config_manager import load_api_keys
    config = load_api_keys()
    name = current_provider(config)
    key = {"gemini": "gemini_api_key", "claude": "anthropic_api_key", "openai": "openai_api_key"}.get(name)
    offline = str(config.get("voice_mode") or "").lower() == "offline"
    if key and not config.get(key) and not offline and not (name == "openai" and config.get("openai_url")):
        return _result("failed", f"No key is set for {name}.", "configuration", "Add the key in Settings.")
    from core.providers import usage
    row = usage.today().get(name, {})
    if row.get("failures", 0) >= 3 and row.get("failures", 0) > row.get("requests", 0):
        return _result("warning", f"{name} failed {row['failures']} times today.", "provider",
                       "Check the network and the account, or choose a second provider in Settings.")
    return _result("ok", f"{name} is set up. Whether it answers was not tested here.")


def _data_files() -> list:
    return sorted(p for pattern in ("*.json", "memory/*.json", "config/*.json") for p in DATA_DIR.glob(pattern)
                  if ".damaged-" not in p.name)


def _damaged() -> list:
    found = []
    for path in _data_files():
        try:
            json.loads(path.read_bytes().decode("utf-8-sig"))
        except ValueError:
            found.append(path)
        except OSError:
            pass
    return found


def _stores() -> dict:
    damaged = _damaged()
    if damaged:
        return _result("failed", "Damaged: " + ", ".join(p.name for p in damaged), "data",
                       "Run recovery: each is set aside, not deleted, and a new one is started.")
    return _result("ok", f"{len(_data_files())} data files read correctly.")


def _memory() -> dict:
    from memory import memory_manager
    facts = sum(len(v) for v in memory_manager.load_memory().values() if isinstance(v, dict))
    return _result("ok", f"{facts} things remembered.")


def _integrations() -> dict:
    from core.integrations import manager
    broken = [f"{a.name}: {manager.status(a.id)['problem']}" for a in manager.accounts().values()
              if manager.status(a.id)["problem"]]
    if broken:
        return _result("warning", "; ".join(broken)[:400], "integration", "Open Services and connect it again.")
    return _result("ok", "No connected service reports a problem.")


def _background() -> dict:
    from core import jobs
    from core.agents import checkpoint
    failed = [j for j in jobs.get_manager().all() if j.error]
    if failed or checkpoint.unfinished():
        return _result("warning", f"{len(failed)} jobs failed this session, {len(checkpoint.unfinished())} runs "
                       "unfinished.", "background", "Open Activity to see why, and continue or dismiss them.")
    return _result("ok", "No failed or unfinished work.")


def _agents() -> dict:
    from core import improve
    found = improve.findings()
    if found:
        return _result("warning", " ".join(found[:3]), "agents", "See Improvement for proposals.")
    return _result("ok", "No agent keeps failing or running slowly.")


def _voice() -> dict:
    try:
        import sounddevice
        devices = sounddevice.query_devices()
    except Exception as error:  # no audio library or no audio system
        return _result("warning", f"Audio is not available ({type(error).__name__}).", "voice",
                       "Check that a sound driver is installed. Typing still works.")
    missing = [what for what, key in (("microphone", "max_input_channels"), ("speaker", "max_output_channels"))
               if not any(d.get(key, 0) for d in devices)]
    if missing:
        return _result("warning", f"No {' or '.join(missing)} found.", "voice", "Plug one in and check Windows sound settings.")
    return _result("ok", "A microphone and a speaker are present.")


def _resources() -> dict:
    import psutil
    free = shutil.disk_usage(DATA_DIR if DATA_DIR.exists() else DATA_DIR.parent).free / 2**30
    used = psutil.Process().memory_info().rss / 2**20
    ram = psutil.virtual_memory().percent
    detail = f"App memory {used:.0f} MB, PC memory {ram:.0f}% used, {free:.1f} GB free for data."
    if free < 1 or ram > 92:
        return _result("warning", detail, "resources", "Close other programs or free disk space.")
    return _result("ok", detail)


def _startup() -> dict:
    from core import diagnostics
    if diagnostics.last_session_unclean:
        return _result("warning", "The app did not close cleanly last time.", "startup",
                       "Export diagnostics from System if it keeps happening.")
    return _result("ok", "The last session ended normally.")


CHECKS = (("AI provider", _provider), ("Stored data", _stores), ("Memory", _memory), ("Services", _integrations),
          ("Background work", _background), ("Agents", _agents), ("Voice", _voice), ("Resources", _resources),
          ("Start-up", _startup))


def run() -> list:
    found = []
    for name, check in CHECKS:
        try:
            result = check()
        except Exception as error:  # one broken check must not hide the others
            result = _result("failed", f"The check itself failed ({type(error).__name__}).", "internal",
                             "Export diagnostics from System and report it.")
        found.append({"name": name, **result, "detail": redact(result["detail"])})
    entry = {"at": datetime.now().isoformat(timespec="seconds"),
             "failed": [c["name"] for c in found if c["status"] == "failed"],
             "warnings": [c["name"] for c in found if c["status"] == "warning"]}
    try:
        with safe_store.lock:
            runs = safe_store.read_json(FILE, {}).get("runs", [])
            safe_store.write_json(FILE, {"runs": [*runs, entry][-KEPT:]})
    except (OSError, ValueError):
        pass
    return found


def history() -> list:
    """Newest first."""
    return list(reversed(safe_store.read_json(FILE, {}).get("runs", [])))


def recover() -> list:
    done = []
    for path in _damaged():
        try:
            safe_store.read_json(path, {})  # does not parse, so it is renamed and kept
            done.append(f"Set {path.name} aside; a new one will be started.")
        except OSError as error:
            done.append(f"Could not set {path.name} aside ({type(error).__name__}).")
    for path in [*DATA_DIR.glob(".*.tmp"), *DATA_DIR.glob("*/.*.tmp")]:
        try:
            if time.time() - os.path.getmtime(path) > _OLD:
                path.unlink()
                done.append(f"Removed the half-written file {path.name}.")
        except OSError:
            pass
    return done or ["Nothing needed recovering."]


def describe(found: list | None = None) -> str:
    found = run() if found is None else found
    order = {"failed": 0, "warning": 1, "ok": 2}
    return "\n".join(f"{c['status'].upper()} — {c['name']}: {c['detail']}" + (f" → {c['advice']}" if c["advice"] else "")
                     for c in sorted(found, key=lambda c: order[c["status"]]))
