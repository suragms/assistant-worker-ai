"""Set lightweight native CPU budgets before NumPy/optional models are imported."""
from __future__ import annotations

import os
import shutil
import sys

from core.resource_governor import PerformanceMode, get_resource_governor

NATIVE_THREAD_VARIABLES = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")


def python_command() -> list[str]:
    """A Python that can run the user's scripts, or [] when there is none.

    Never the installed app's own program: given a script, it only starts itself again.
    """
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    for name, options in (("py", ["-3"]), ("python3", []), ("python", [])):
        found = shutil.which(name)
        if found:
            return [found, *options]
    return []


def configure_native_threads(preferred_mode=None, governor=None):
    """Startup-only limits: stable ECO hardware or a saved ECO preference.

Transient pressure does not permanently resize native pools. Explicit user
environment values win. Changing native pool size after import requires restart;
visual, observation and task-admission policy remains live/reversible.
"""
    governor = governor or get_resource_governor()
    if preferred_mode is None:
        try:
            from PyQt6.QtCore import QSettings
            preferred_mode = QSettings("AssistantWorker", "DesktopAgent").value("performance_mode", "AUTO")
        except (ImportError, OSError):
            preferred_mode = "AUTO"
    selected = str(getattr(preferred_mode, "value", preferred_mode)).upper()
    if governor.hardware_tier != PerformanceMode.ECO and selected != "ECO":
        return {}
    applied = {}
    for name in NATIVE_THREAD_VARIABLES:
        if name not in os.environ:
            os.environ[name] = "1"
            applied[name] = "1"
    return applied
