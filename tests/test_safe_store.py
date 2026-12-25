"""Settings, memory and routines survive a damaged file, a failed write and two writers."""
import json
import threading
import time
from pathlib import Path

import pytest

from core import routines, safe_store
from memory import config_manager, memory_manager


@pytest.fixture
def stores(monkeypatch, tmp_path):
    monkeypatch.setattr(config_manager, "CONFIG_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(config_manager, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    monkeypatch.setattr(routines, "ROUTINES_FILE", tmp_path / "routines.json")
    return tmp_path


def kept_aside(folder: Path, stem: str) -> list:
    return [p.read_text(encoding="utf-8") for p in folder.glob(f"{stem}.damaged-*")]


def test_a_damaged_settings_file_is_kept_aside(stores):
    (stores / "api_keys.json").write_text('{"gemini_api_key": "half', encoding="utf-8")
    assert config_manager.load_api_keys() == {}
    config_manager.save_assistant_config("Robin", "Sam")
    assert config_manager.get_assistant_name() == "Robin"
    assert kept_aside(stores, "api_keys") == ['{"gemini_api_key": "half'], "nothing of it is lost"


def test_a_damaged_memory_is_kept_aside(stores):
    (stores / "long_term.json").write_text("{ broken", encoding="utf-8")
    memory_manager.update_memory({"identity": {"name": {"value": "Sam"}}})
    assert memory_manager.load_memory()["identity"]["name"]["value"] == "Sam"
    assert kept_aside(stores, "long_term") == ["{ broken"]


def test_damaged_routines_are_kept_aside(stores):
    (stores / "routines.json").write_text("[1,", encoding="utf-8")
    assert routines.load() == {}
    assert kept_aside(stores, "routines") == ["[1,"]


def test_the_user_is_told_even_if_nothing_was_listening_yet(stores, monkeypatch):
    monkeypatch.setattr(safe_store, "_listener", None)
    monkeypatch.setattr(safe_store, "_waiting", [])
    (stores / "api_keys.json").write_text("{", encoding="utf-8")
    config_manager.load_api_keys()  # as at start-up, before there is a window
    told = []
    safe_store.set_problem_listener(told.append)
    assert len(told) == 1 and "api_keys.json was damaged" in told[0] and "api_keys.damaged-" in told[0]


def test_a_file_saved_with_a_byte_order_mark_is_not_damaged(stores):
    (stores / "api_keys.json").write_text('{"user_name": "Sam"}', encoding="utf-8-sig")
    assert config_manager.get_user_name() == "Sam" and not list(stores.glob("*.damaged-*"))


def test_a_failed_write_leaves_the_old_file(stores, monkeypatch):
    target = stores / "data.json"
    safe_store.write_json(target, {"keep": "me"})

    def full_disk(*args, **kwargs):
        raise OSError("No space left")
    monkeypatch.setattr(safe_store.os, "fsync", full_disk)
    with pytest.raises(OSError):
        safe_store.write_json(target, {"keep": "new"})
    assert json.loads(target.read_text(encoding="utf-8")) == {"keep": "me"}
    assert [p.name for p in stores.iterdir()] == ["data.json"], "no half-written file stays behind"


def test_a_file_that_cannot_be_read_is_not_overwritten(stores, monkeypatch):
    config_manager.save_assistant_config("Robin", "Sam")
    real = Path.read_bytes

    def locked(path):
        if path.name == "api_keys.json":
            raise PermissionError("in use")
        return real(path)
    monkeypatch.setattr(Path, "read_bytes", locked)
    with pytest.raises(PermissionError):
        config_manager.save_assistant_config("Other", "Person")
    monkeypatch.undo()
    assert "Robin" in (stores / "api_keys.json").read_text(encoding="utf-8")


def test_forgetting_from_a_file_that_cannot_be_read_says_so(stores, monkeypatch):
    memory_manager.update_memory({"notes": {"tea": {"value": "green"}}})

    def locked(path):
        raise PermissionError("in use")
    monkeypatch.setattr(Path, "read_bytes", locked)
    assert memory_manager.forget("tea").startswith("Could not forget")


def together(*jobs):
    threads = [threading.Thread(target=job) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)


def test_concurrent_updates_keep_both(stores, monkeypatch):
    real = safe_store.read_json

    def slow(path, default):  # widens the moment between reading and writing
        data = real(path, default)
        time.sleep(.01)
        return data
    monkeypatch.setattr(safe_store, "read_json", slow)
    together(*[lambda n=n: memory_manager.update_memory({"notes": {f"fact{n}": {"value": str(n)}}})
               for n in range(8)],
             *[lambda n=n: config_manager._patch_config(**{f"setting{n}": n}) for n in range(8)],
             lambda: memory_manager.save_session_summary("Planned the week."))
    kept = memory_manager.load_memory()
    assert sorted(kept["notes"]) == [f"fact{n}" for n in range(8)]
    assert [s["summary"] for s in kept["sessions"]] == ["Planned the week."]
    assert sorted(k for k in config_manager.load_api_keys()) == sorted(f"setting{n}" for n in range(8))
