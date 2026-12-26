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
# Where keys and passwords are kept.
_SECRET_FOLDERS = (".ssh", ".aws", ".gnupg", ".azure", ".kube", "microsoft/credentials", "microsoft/protect")
_SECRET_NAMES = frozenset({
    ".env", ".netrc", "_netrc", ".git-credentials", ".npmrc", ".pypirc", "api_keys.json", "cookies",
    "credentials", "credentials.json", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa", "key4.db",
    "login data", "logins.json", "secrets.json", "token.json"})
_SECRET_SUFFIXES = frozenset({".jks", ".kdbx", ".key", ".keystore", ".p12", ".pem", ".pfx", ".ppk"})

# In the app's own folder: account sign-ins, and what unfinished work found. Copies beside them too.
_OWN_SECRETS = ("connections.", "unfinished_runs.")

SECRET_REFUSAL = "That is where keys or passwords are kept, so I do not read, copy, move or send it."


def _as_windows_reads(name: str) -> str:
    """A name as Windows opens it: no data stream, no trailing dots or spaces."""
    return name.split(":", 1)[0].rstrip(" .").lower()


def _spellings(path: Path):
    """The path as given and as it resolves, so a link does not hide where it leads."""
    yield path
    try:
        yield path.resolve()
    except (OSError, RuntimeError):
        pass


def _inside(path: Path, folders) -> bool:
    parts = "/".join(_as_windows_reads(part) for part in path.parts)
    return any(f"/{folder}/" in f"/{parts}/" for folder in folders)


def is_startup(path: Path) -> bool:
    """True when what is put here starts by itself at the next sign-in."""
    path = Path(path)
    return (_as_windows_reads(path.name) in _STARTUP_FILES
            or any(_inside(spelling, _STARTUP_FOLDERS) for spelling in _spellings(path)))


def runs_on_its_own(path: Path) -> bool:
    """True when writing this path could run something the user never approved."""
    path = Path(path)
    return Path(_as_windows_reads(path.name)).suffix in _RUNNABLE or is_startup(path)


def is_secret(path: Path) -> bool:
    """True for files and places that hold keys and passwords, the app's own settings among them."""
    from core import paths
    for spelling in _spellings(Path(path)):
        name = _as_windows_reads(spelling.name)
        if (name in _SECRET_NAMES or name.startswith(".env.") or Path(name).suffix in _SECRET_SUFFIXES
                or _inside(spelling, _SECRET_FOLDERS) or spelling.is_relative_to(paths.CONFIG_DIR)
                or name.startswith(_OWN_SECRETS) and spelling.is_relative_to(paths.USER_DATA_DIR)):
            return True
    return False


def is_plain_name(name: str) -> bool:
    """True for the name of one file: no folders, no drive, nothing that means "up"."""
    name = str(name or "").strip()
    return bool(name.rstrip(" .")) and not set("\\/:") & set(name)
