import os
import subprocess
from pathlib import Path

def get_startup_folder() -> Path:
    # Windows startup folder
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"

def get_shortcut_path() -> Path:
    return get_startup_folder() / "Assistant Worker.lnk"

def is_enabled() -> bool:
    return get_shortcut_path().exists()

def make_shortcut(path: Path) -> None:
    """A shortcut that starts this app, with its own icon and without a console window."""
    from win32com.client import Dispatch

    from core.autostart import command
    from core.paths import get_icon_path
    program, *arguments = command()
    shell = Dispatch('WScript.Shell')
    shortcut = shell.CreateShortCut(str(path))
    shortcut.TargetPath = program
    shortcut.Arguments = subprocess.list2cmdline(arguments)
    shortcut.WorkingDirectory = str(Path(arguments[0] if arguments else program).parent)
    shortcut.Description = "Assistant Worker"
    if get_icon_path().exists():
        shortcut.IconLocation = str(get_icon_path())
    shortcut.save()

def enable_startup():
    startup_folder = get_startup_folder()
    startup_folder.mkdir(parents=True, exist_ok=True)
    make_shortcut(get_shortcut_path())

def disable_startup():
    path = get_shortcut_path()
    if path.exists():
        path.unlink()
