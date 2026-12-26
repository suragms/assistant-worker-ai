"""Account sign-ins on disk. Secrets are encrypted for the signed-in Windows user (DPAPI)."""
from __future__ import annotations

import os

from core import safe_store, secret_store
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "connections.json"
SECRET = ("access_token", "refresh_token", "client_secret")


def load(account: str) -> dict:
    """What is stored for one account, secrets readable. A secret that cannot be read is ""."""
    entry = dict(safe_store.read_json(FILE, {}).get(account, {}))
    for key in SECRET:
        if entry.get(key):
            entry[key] = secret_store.reveal(entry[key])
    return entry


def _write(data: dict) -> None:
    safe_store.write_json(FILE, data)
    if os.name != "nt":
        try:
            os.chmod(FILE, 0o600)
        except OSError:
            pass


def update(account: str, **fields) -> None:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        entry = data.setdefault(account, {})
        for key, value in fields.items():
            entry[key] = secret_store.protect(value) if key in SECRET and value else value
        _write(data)


def forget(account: str) -> None:
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        if data.pop(account, None) is not None:
            _write(data)
