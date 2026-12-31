"""A newer release: find it, download it, check it, install it over this one.

Nothing is looked for unless the user asks. A download is kept only if it matches the checksum
the release lists; that shows it arrived unchanged, not who built it, as the installer is not
signed. User data lives outside the program folder and is backed up before the installer runs.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from core import data_control, safe_store
from core.paths import USER_DATA_DIR
from core.version import VERSION

REPOSITORY = "suragms/assistant-worker-ai"
API = f"https://api.github.com/repos/{REPOSITORY}/releases"
RELEASE_FILES = f"https://github.com/{REPOSITORY}/releases/download/"
FOLDER = USER_DATA_DIR / "updates"
BACKUPS = USER_DATA_DIR / "backups"
WINDOWS = __import__("os").name == "nt"
MAX_SETUP = 600 * 1024 * 1024
_REDIRECT_HOSTS = {"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"}
_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?")


class UpdateError(ValueError):
    """A sentence for the user."""


@dataclass
class Release:
    version: str
    notes: str
    page: str
    setup: str  # download address
    sums: str


def version_key(version: str) -> tuple:
    found = _VERSION.fullmatch(version)
    if not found:
        raise ValueError(version)
    major, minor, patch, beta = found.groups()
    return int(major), int(minor), int(patch), 0 if beta else 1, int(beta or 0)


def _get(url: str):
    """The release list as data, or a file's bytes."""
    import requests
    with requests.get(url, timeout=30, stream=True) as reply:
        reply.raise_for_status()
        final = urlsplit(reply.url)
        if final.scheme != "https" or final.hostname not in _REDIRECT_HOSTS | {"api.github.com"}:
            raise OSError(f"redirected to {final.hostname}")
        if url == API:
            return reply.json()
        body = bytearray()
        for chunk in reply.iter_content(1 << 20):
            body += chunk
            if len(body) > MAX_SETUP:
                raise OSError("the file is far larger than an installer")
        return bytes(body)


def _fetch(get, url: str, what: str):
    try:
        return get(url)
    except Exception as error:  # the network library has many kinds of error
        raise UpdateError(f"Could not {what}: {error}") from None


def check(get=_get, current: str = VERSION) -> Release | None:
    """The newest release above this one, or None. A final release is not offered betas."""
    listed = _fetch(get, API, "ask GitHub for releases")
    best = None
    for item in listed if isinstance(listed, list) else []:
        version = str(item.get("tag_name") or "").removeprefix("v")
        if item.get("draft") or not _VERSION.fullmatch(version):
            continue
        key = version_key(version)
        if key <= version_key(current) or (key[3] == 0 and version_key(current)[3] == 1):
            continue
        files = {a.get("name"): str(a.get("browser_download_url") or "") for a in item.get("assets") or []}
        setup, sums = files.get(f"AssistantWorker-Setup-{version}.exe", ""), files.get("SHA256SUMS.txt", "")
        if not (setup.startswith(RELEASE_FILES) and sums.startswith(RELEASE_FILES)):
            continue
        if best is None or key > version_key(best.version):
            best = Release(version, str(item.get("body") or "")[:4000], str(item.get("html_url") or ""), setup, sums)
    return best


def _checksum_file(path: Path) -> Path:
    return path.with_name(path.name + ".sha256")


def download(release: Release, folder: Path | None = None, get=_get) -> Path:
    name = release.setup.rsplit("/", 1)[1]
    sums = _fetch(get, release.sums, "download the checksums").decode("utf-8", errors="replace")
    listed = next((line.split()[0].lower() for line in sums.splitlines()
                   if line.split()[1:] == [name]), "")
    if not re.fullmatch(r"[0-9a-f]{64}", listed):
        raise UpdateError("The release lists no checksum for its installer, so it was not downloaded.")
    content = _fetch(get, release.setup, "download the installer")
    if hashlib.sha256(content).hexdigest() != listed:
        raise UpdateError("The download does not match the release's checksum, so it was thrown away.")
    folder = Path(folder or FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    part = target.with_suffix(".part")
    try:
        part.write_bytes(content)
        part.replace(target)
        safe_store.write_json(_checksum_file(target), {"sha256": listed})
    except OSError as error:
        part.unlink(missing_ok=True)
        raise UpdateError(f"The installer could not be saved: {error}") from None
    return target


def install(path: Path, run=subprocess.Popen) -> None:
    """Back up, check the file once more, then open the installer. It asks its own questions."""
    if not WINDOWS:
        raise UpdateError("Updates are installed only on Windows.")
    path = Path(path)
    try:
        listed = safe_store.read_json(_checksum_file(path), {}).get("sha256")
        if hashlib.sha256(path.read_bytes()).hexdigest() != listed:
            raise UpdateError("The installer changed after it was checked, so it was not run.")
        data_control.backup(BACKUPS)
    except data_control.DataError as error:
        raise UpdateError(f"Your data could not be backed up first, so nothing was installed. {error}") from None
    except OSError as error:
        raise UpdateError(f"Nothing was installed: {error}") from None
    try:
        run([str(path)])
    except OSError as error:
        raise UpdateError(f"The installer could not be started: {error}") from None
