"""Start with the computer. On Windows this is a shortcut in the user's Startup folder."""
from __future__ import annotations

import sys
from pathlib import Path

_MAIN = Path(__file__).resolve().parent.parent / "main.py"
_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def command() -> list[str]:
    """Program and arguments that start this app, installed or from its source."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    program = Path(sys.executable)
    without_console = program.with_name("pythonw.exe")
    return [str(without_console if without_console.exists() else program), str(_MAIN)]


def _files() -> list[Path]:
    """Entries on macOS and Linux; the first is written, the others are from older versions."""
    home = Path.home()
    if sys.platform == "darwin":
        agents = home / "Library" / "LaunchAgents"
        return [agents / "com.assistantworker.assistant.plist", agents / "com.jarvis.assistant.plist"]
    entries = home / ".config" / "autostart"
    return [entries / "assistantworker.desktop", entries / "jarvis.desktop"]


def _old_run_entry(remove=False) -> bool:
    """Earlier versions could add a second entry, in the registry, that started the app twice."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN, 0,
                            winreg.KEY_READ | (winreg.KEY_SET_VALUE if remove else 0)) as key:
            winreg.QueryValueEx(key, "Assistant Worker_AI")
            if remove:
                winreg.DeleteValue(key, "Assistant Worker_AI")
            return True
    except OSError:
        return False


def is_enabled() -> bool:
    if sys.platform == "win32":
        from core import windows_startup
        return windows_startup.is_enabled() or _old_run_entry()
    return any(path.exists() for path in _files())


def set_enabled(on: bool) -> None:
    """Raises OSError when the system refuses."""
    from memory.config_manager import save_start_on_startup
    if sys.platform == "win32":
        from core import windows_startup
        _old_run_entry(remove=True)
        (windows_startup.enable_startup if on else windows_startup.disable_startup)()
    else:
        first, *_ = _files()
        for path in _files():
            path.unlink(missing_ok=True)
        if on:
            first.parent.mkdir(parents=True, exist_ok=True)
            first.write_text(_entry(), encoding="utf-8")
    save_start_on_startup(bool(on))


def _entry() -> str:
    if sys.platform != "darwin":
        return ("[Desktop Entry]\nName=Assistant Worker\n"
                f"Exec={' '.join(command())}\nType=Application\nTerminal=false\nX-GNOME-Autostart-enabled=true\n")
    from xml.sax.saxutils import escape
    arguments = "".join(f"    <string>{escape(part)}</string>\n" for part in command())
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n  <key>Label</key><string>com.assistantworker.assistant</string>\n'
            f'  <key>ProgramArguments</key><array>\n{arguments}  </array>\n'
            '  <key>RunAtLoad</key><true/>\n</dict></plist>\n')
