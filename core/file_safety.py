"""What may not happen to a file without the user knowing."""
from __future__ import annotations

from pathlib import Path

# Windows runs these when they are opened, without asking anything further.
_RUNNABLE = frozenset({
    ".exe", ".com", ".scr", ".pif", ".cpl", ".msc", ".msi", ".msp", ".dll", ".jar", ".bat", ".cmd", ".ps1",
    ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".lnk", ".url", ".reg", ".inf", ".scf",
    ".chm", ".pyw", ".application", ".appref-ms", ".settingcontent-ms",
})
# What is put here starts by itself at the next sign-in.
_STARTUP_FOLDERS = ("start menu/programs/startup", ".config/autostart", "library/launchagents")
_STARTUP_FILES = frozenset({".bashrc", ".bash_profile", ".profile", ".zshrc", ".zprofile"})


def _as_windows_reads(name: str) -> str:
    """A name as Windows opens it: no data stream, no trailing dots or spaces."""
    return name.split(":", 1)[0].rstrip(" .").lower()


def runs_on_its_own(path: Path) -> bool:
    """True when writing this path could run something the user never approved."""
    path = Path(path)
    name = _as_windows_reads(path.name)
    if Path(name).suffix in _RUNNABLE or name in _STARTUP_FILES:
        return True
    try:
        path = path.resolve()
    except OSError:
        pass
    folders = "/".join(_as_windows_reads(part) for part in path.parts)
    return any(f"/{folder}/" in f"/{folders}/" for folder in _STARTUP_FOLDERS)
