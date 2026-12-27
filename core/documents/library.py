"""The documents the user has chosen to keep at hand: their paths, never a copy of them."""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from core import safe_store
from core.documents import extract
from core.paths import USER_DATA_DIR

FILE = USER_DATA_DIR / "documents.json"
KEPT = 200
_cache: dict = {}  # path -> (modified, size, Document)


def entries() -> list:
    """Newest first."""
    return list(reversed(safe_store.read_json(FILE, {}).get("documents", [])))


def add(path) -> dict:
    path = extract.checked(path)
    if path.suffix.lower() not in extract.KINDS:
        raise extract.DocumentError(f"Files of type {path.suffix or '(none)'} cannot be read as documents.")
    entry = {"path": str(path), "name": path.name, "added": datetime.now().isoformat(timespec="seconds")}
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        data["documents"] = [d for d in data.get("documents", []) if d["path"] != entry["path"]][-KEPT + 1:] + [entry]
        safe_store.write_json(FILE, data)
    return entry


def duplicates() -> list:
    """Groups of names of listed documents whose files are exactly the same."""
    seen: dict = {}
    for entry in entries():
        path = Path(entry["path"])
        try:
            if path.stat().st_size > extract.MAX_BYTES:
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            continue  # moved or unreadable
        seen.setdefault(digest, []).append(entry["name"])
    return [names for names in seen.values() if len(names) > 1]


def find(name: str) -> dict | None:
    wanted = str(name or "").strip().strip('"').lower()
    if not wanted:
        return None
    listed = entries()
    for entry in listed:
        if wanted in (entry["path"].lower(), entry["name"].lower()):
            return entry
    matches = [e for e in listed if wanted in e["name"].lower()]
    return matches[0] if len(matches) == 1 else None


def remove(name: str) -> bool:
    """Take it off the list. The file itself stays."""
    entry = find(name)
    if entry is None:
        return False
    with safe_store.lock:
        data = safe_store.read_json(FILE, {})
        data["documents"] = [d for d in data.get("documents", []) if d["path"] != entry["path"]]
        safe_store.write_json(FILE, data)
    _cache.pop(entry["path"], None)
    return True


def open_document(name_or_path: str, ocr=None) -> extract.Document:
    """A listed document by name, or any file by its path. Read again only when it changed."""
    entry = find(name_or_path)
    path = extract.checked(entry["path"] if entry else name_or_path)
    state = path.stat()
    held = _cache.get(str(path))
    if held and held[:2] == (state.st_mtime_ns, state.st_size):
        return held[2]
    document = extract.read(path, ocr=ocr)
    _cache[str(path)] = (state.st_mtime_ns, state.st_size, document)
    while len(_cache) > 8:
        _cache.pop(next(iter(_cache)))
    return document


def latest(folder: str | None = None, containing: str = "") -> Path | None:
    """The most recently changed readable document in `folder` whose name holds `containing`."""
    where = Path(folder) if folder else Path.home() / "Documents"
    if not where.is_dir():
        return None
    words = [w for w in containing.lower().split() if w]
    best, newest, looked = None, 0.0, 0
    for path in where.rglob("*"):
        looked += 1
        if looked > 5000:
            break
        if path.suffix.lower() not in extract.KINDS or extract.KINDS[path.suffix.lower()] == "image":
            continue
        if words and not all(w in path.name.lower() for w in words):
            continue
        try:
            changed = path.stat().st_mtime
        except OSError:
            continue
        if path.is_file() and changed > newest:
            best, newest = path, changed
    return best
