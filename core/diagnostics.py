"""What is wrong, and what can be shown to someone who helps.

The report holds states, counts and error lines. It holds no conversation, memory, mail or file
contents and no task titles, and an export has keys, addresses and the user's name taken out.
"""
from __future__ import annotations

import faulthandler
import getpass
import json
import logging
import os
import platform
import re
import statistics
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

from core.app_logging import redact
from core.paths import LOGS_DIR, USER_DATA_DIR as DATA_DIR
from core.version import VERSION

logger = logging.getLogger(__name__)

TIMINGS: dict = {}  # tool -> its last durations in milliseconds, this session only
_KEPT = 200
_MARKER = "running.marker"
_crash_file = None  # faulthandler writes to it while the process dies
last_session_unclean = False


# ── crashes and sessions ─────────────────────────────────────────────────────

def watch_for_crashes(folder: Path = LOGS_DIR) -> None:
    """Errors on background threads and native crashes would otherwise leave nothing behind."""
    global _crash_file
    before = threading.excepthook

    def thread_failed(failure):
        if failure.exc_type is not SystemExit:
            logger.critical("Unhandled error on thread %s", failure.thread.name if failure.thread else "?",
                            exc_info=(failure.exc_type, failure.exc_value, failure.exc_traceback))
        if before is not threading.__excepthook__:
            before(failure)

    threading.excepthook = thread_failed
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _crash_file = open(folder / "native_crash.log", "a", encoding="utf-8")
        faulthandler.enable(file=_crash_file)
    except (OSError, ValueError) as error:
        logger.warning("Native crashes will not be recorded: %s", error)


def begin_session(folder: Path = LOGS_DIR) -> bool:
    """True when the last session never ended: a crash, a power cut or a killed process."""
    global last_session_unclean
    marker = folder / _MARKER
    try:
        folder.mkdir(parents=True, exist_ok=True)
        unclean = last_session_unclean = marker.exists()
        marker.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    except OSError:
        return False
    if unclean:
        logger.warning("The last session did not end cleanly.")
    return unclean


def end_session(folder: Path = LOGS_DIR) -> None:
    try:
        (folder / _MARKER).unlink(missing_ok=True)
    except OSError:
        pass


# ── timings ──────────────────────────────────────────────────────────────────

def record(name: str, milliseconds: float) -> None:
    TIMINGS.setdefault(name, deque(maxlen=_KEPT)).append(milliseconds)


def timings() -> list:
    """(tool, calls, median ms, slowest ms), the slowest first."""
    rows = [(name, len(took), round(statistics.median(took)), round(max(took)))
            for name, took in list(TIMINGS.items()) if took]
    return sorted(rows, key=lambda row: row[3], reverse=True)


# ── the report ───────────────────────────────────────────────────────────────

def _application() -> list:
    return [f"Version: {VERSION}" + (" (installed)" if getattr(sys, "frozen", False) else " (from source)"),
            f"Python: {platform.python_version()}", f"System: {platform.system()} {platform.release()}"]


def _resources() -> list:
    import shutil

    import psutil
    process = psutil.Process()
    return [f"Memory used by the app: {process.memory_info().rss / 2**20:.0f} MB",
            f"Threads: {process.num_threads()}",
            f"Free disk for its data: {shutil.disk_usage(DATA_DIR if DATA_DIR.exists() else Path.home()).free / 2**30:.1f} GB"]


def _provider() -> list:
    from core.providers import describe
    from memory.config_manager import load_api_keys
    name, model = describe(load_api_keys())
    return [f"Provider: {name}", f"Model: {model}"]


def _integrations() -> list:
    from core.integrations import manager
    lines = []
    for account in manager.accounts().values():
        state = manager.status(account.id)
        on = ", ".join(f"{k} {v}" for k, v in state["levels"].items() if v != "off")
        lines.append(f"{account.name}: {state['state']}" + (f" ({on})" if on else "")
                     + (f" — {state['problem']}" if state["problem"] else ""))
    return lines


def _stores() -> list:
    lines = []
    for path in sorted([*DATA_DIR.glob("*.json"), *DATA_DIR.glob("memory/*.json"), *DATA_DIR.glob("config/*.json")]):
        try:
            json.loads(path.read_bytes().decode("utf-8-sig"))
            state = "damaged copy kept" if ".damaged-" in path.name else "fine"
        except ValueError:
            state = "damaged"
        except OSError:
            state = "cannot be read"
        lines.append(f"{path.name}: {state}, {path.stat().st_size / 1024:.0f} KB")
    return lines or ["Nothing stored yet."]


def _background() -> list:
    from core import jobs
    from core.agents import checkpoint
    found = jobs.get_manager().all()
    lines = [f"Unfinished runs kept: {len(checkpoint.unfinished())}"]
    lines += [f"{job.kind}: {job.state}" + (f" ({job.error.get('code')})" if job.error else "") for job in found[:20]]
    return lines


def _timings() -> list:
    return [f"{name}: {count} calls, median {median} ms, slowest {slowest} ms"
            for name, count, median, slowest in timings()[:20]] or ["No tool has run yet."]


def _problems(limit: int = 30) -> list:
    """Warnings and errors from the log. Ordinary lines are left out: they can quote the user."""
    found: deque = deque(maxlen=limit)
    for name in ("assistant_worker.log", "native_crash.log"):
        try:
            with open(LOGS_DIR / name, encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if name == "native_crash.log" or re.search(r"\b(WARNING|ERROR|CRITICAL)\b", line):
                        found.append(line.rstrip()[:300])
        except OSError:
            pass
    return list(found) or ["None recorded."]


def report() -> str:
    sections = (("Application", _application), ("Resources", _resources), ("AI provider", _provider),
                ("Connected services", _integrations), ("Stored data", _stores), ("Background work", _background),
                ("Tool timings", _timings), ("Recent problems", _problems))
    text = [f"# Assistant Worker diagnostics, {datetime.now():%Y-%m-%d %H:%M}"]
    for title, section in sections:
        try:
            lines = section()
        except Exception as error:  # one broken area must not hide the others
            lines = [f"Could not be read ({type(error).__name__})."]
        text += ["", f"## {title}", *lines]
    return "\n".join(text) + "\n"


def anonymise(text: str) -> str:
    text = redact(text)
    home = str(Path.home())
    for spelling in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
        if len(spelling) > 3:
            text = re.sub(re.escape(spelling), "<home>", text, flags=re.I)
    for name in {getpass.getuser(), os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")}:
        if len(name) > 2 and name.lower() not in ("root", "user", "admin"):
            text = re.sub(re.escape(name), "<name>", text, flags=re.I)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<address>", text)
    return re.sub(r"\b(?!127\.)\d{1,3}(\.\d{1,3}){3}\b", "<ip>", text)


def export(path) -> Path:
    path = Path(path)
    path.write_text(anonymise(report()), encoding="utf-8")
    return path
