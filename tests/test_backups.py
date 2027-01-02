"""Backups: what is in one, settings without keys, and the optional schedule. DPAPI is a stand-in."""
from datetime import datetime, timedelta

import pytest

from core import data_control, goals, secret_store
from core import backups
from core.paths import CONFIG_FILE  # noqa: F401  (redirected below)


@pytest.fixture(autouse=True)
def encrypted(monkeypatch, tmp_path):
    monkeypatch.setattr(secret_store, "AVAILABLE", True)
    monkeypatch.setattr(secret_store, "protect", lambda v: secret_store.PREFIX + v)
    monkeypatch.setattr(secret_store, "reveal", lambda v: v.removeprefix(secret_store.PREFIX))
    monkeypatch.setattr(data_control, "SETTINGS", tmp_path / "config" / "api_keys.json")
    monkeypatch.setattr(backups, "FOLDER", tmp_path / "backups")
    monkeypatch.setattr(backups, "STATE", tmp_path / "backup_state.json")


def settings(values=None):
    from core import safe_store
    if values is not None:
        safe_store.write_json(data_control.SETTINGS, values)
    return safe_store.read_json(data_control.SETTINGS, {})


def test_settings_are_backed_up_without_any_key_and_restored_without_touching_keys():
    settings({"gemini_api_key": "dpapi:secret", "some_token": "t", "phone_password": "p", "voice_name": "Kore"})
    path = backups.make()
    assert "secret" not in str(data_control.read_backup(path))
    assert data_control.read_backup(path)["preferences"] == {"voice_name": "Kore"}
    settings({"gemini_api_key": "dpapi:newer", "voice_name": "Puck"})
    data_control.restore(data_control.read_backup(path))
    assert settings() == {"gemini_api_key": "dpapi:newer", "voice_name": "Kore"}


def test_the_preview_counts_what_a_restore_would_replace():
    goals.add("Ship it", milestones=["a"])
    said = backups.preview(backups.make())
    assert "goals: 1" in said and "keys are not in a backup" in said


def test_a_damaged_backup_is_reported(tmp_path):
    bad = tmp_path / "x.awbackup"
    bad.write_text("dpapi:not base64 at all")
    with pytest.raises(data_control.DataError):
        backups.preview(bad)


def test_the_schedule_makes_one_when_due_and_keeps_only_the_last_seven():
    start = datetime(2026, 1, 1, 9)
    assert backups.run_due(start) is None  # off until chosen
    backups.set_every("day")
    assert backups.run_due(start)
    assert backups.run_due(start + timedelta(hours=5)) is None
    for day in range(1, 10):
        assert backups.run_due(start + timedelta(days=day))
    assert len(list(backups.FOLDER.glob("*.awbackup"))) == backups.KEPT
    with pytest.raises(data_control.DataError):
        backups.set_every("minute")


def test_a_backup_folder_the_user_chose_by_hand_is_never_pruned(tmp_path):
    mine = [backups.make(tmp_path / "mine") for _ in range(9)]
    assert all(path.exists() for path in mine)
