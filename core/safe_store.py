"""JSON files that survive a bad write and a damaged disk.

A file is written beside itself and swapped in, so it is always the old one or the new one.
One that no longer parses is renamed and kept instead of being written over.
"""
import json
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

lock = threading.RLock()  # held for a read, a change and a write that belong together
_listener = None
_waiting: list = []  # what was found before there was anything to tell


def set_problem_listener(listener) -> None:
    """Who is told when a file had to be set aside, including what already happened."""
    global _listener
    with lock:
        _listener = listener
        waiting = _waiting[:]
        _waiting.clear()
    for text in waiting:
        listener(text)


def _report(text: str) -> None:
    print(f"[Storage] {text}")
    if _listener is None:
        _waiting.append(text)
        return
    try:
        _listener(text)
    except Exception as error:  # telling must never stop the reading
        print(f"[Storage] Could not report it: {error}")


def read_json(path: Path, default):
    """What the file holds, or `default` if there is none or it was damaged.

    A file that is there but cannot be read raises OSError: writing over it would lose it.
    """
    with lock:
        try:
            data = json.loads(path.read_bytes().decode("utf-8-sig"))
            if isinstance(data, type(default)):
                return data
        except FileNotFoundError:
            return default
        except ValueError:  # not JSON, or not text
            pass
        aside = path.with_name(f"{path.stem}.damaged-{datetime.now():%Y%m%d-%H%M%S-%f}{path.suffix}")
        os.replace(path, aside)
        _report(f"{path.name} was damaged. It was kept as {aside.name}, beside a new one.")
        return default


def write_json(path: Path, data) -> None:
    with lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(5):
                try:
                    os.replace(temporary, path)
                    return
                except PermissionError:  # Windows, while another program looks at the file
                    if attempt == 4:
                        raise
                    time.sleep(.05)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def update_json(path: Path, change) -> dict:
    """Read, change and write as one step. `change(data)` edits the dictionary in place."""
    with lock:
        data = read_json(path, {})
        change(data)
        write_json(path, data)
        return data
