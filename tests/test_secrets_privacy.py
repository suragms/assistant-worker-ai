"""Keys on disk and in logs, and what memory refuses to keep."""
import json
import logging
import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import app_logging, secret_store
from memory import config_manager, memory_manager, privacy

GEMINI = "AIza" + "B" * 35
OPENAI = "sk-proj-" + "a1B2_c3D4-" * 4
CLAUDE = "sk-ant-api03-" + "x9Y8-z7W6_" * 5


@pytest.fixture
def locked(monkeypatch):
    """Windows' data protection, stood in for by something just as unreadable on any system."""
    def crypt(data, protect):
        if protect:
            return b"LOCKED" + bytes(reversed(data))
        if not data.startswith(b"LOCKED"):
            raise OSError("stored for somebody else")
        return bytes(reversed(data[6:]))
    monkeypatch.setattr(secret_store, "AVAILABLE", True)
    monkeypatch.setattr(secret_store, "_crypt", crypt)


@pytest.fixture
def settings(monkeypatch, tmp_path):
    path = tmp_path / "api_keys.json"
    monkeypatch.setattr(config_manager, "CONFIG_FILE", path)
    monkeypatch.setattr(config_manager, "CONFIG_DIR", tmp_path)
    return path


@pytest.fixture
def remembered(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    told = []
    monkeypatch.setattr(memory_manager, "_trim_notifier", told.append)
    return told


# ── Keys on disk ─────────────────────────────────────────────────────────────

def test_keys_are_not_stored_readable(locked, settings):
    config_manager.save_ai_settings({"gemini_api_key": GEMINI, "openai_api_key": OPENAI,
                                     "anthropic_api_key": CLAUDE, "openai_model": "gpt-test"})
    on_disk = settings.read_text(encoding="utf-8")
    assert GEMINI not in on_disk and OPENAI not in on_disk and CLAUDE not in on_disk
    assert "gpt-test" in on_disk, "only keys are hidden"
    loaded = config_manager.load_api_keys()
    assert (loaded["gemini_api_key"], loaded["openai_api_key"], loaded["anthropic_api_key"]) == (GEMINI, OPENAI, CLAUDE)
    assert config_manager.get_gemini_key() == GEMINI and config_manager.is_configured()


def test_the_first_key_from_setup_is_not_stored_readable(locked, settings):
    config_manager.save_api_keys(GEMINI)
    assert GEMINI not in settings.read_text(encoding="utf-8")
    assert config_manager.get_gemini_key() == GEMINI


def test_saving_something_else_leaves_stored_keys_locked(locked, settings):
    config_manager.save_api_keys(GEMINI)
    config_manager.save_assistant_config("Robin", "Sam")
    config_manager.save_brief_enabled(False)
    assert GEMINI not in settings.read_text(encoding="utf-8")
    assert config_manager.get_gemini_key() == GEMINI and config_manager.get_assistant_name() == "Robin"


def test_old_plain_keys_still_load_and_are_locked_at_start(locked, settings):
    settings.write_text(json.dumps({"gemini_api_key": GEMINI, "os_system": "windows"}), encoding="utf-8")
    assert config_manager.get_gemini_key() == GEMINI
    config_manager.protect_stored_keys()
    assert GEMINI not in settings.read_text(encoding="utf-8")
    assert config_manager.load_api_keys() == {"gemini_api_key": GEMINI, "os_system": "windows"}


def test_a_damaged_settings_file_is_left_as_it_is(locked, settings):
    settings.write_text("{ not json", encoding="utf-8")
    config_manager.protect_stored_keys()
    assert settings.read_text(encoding="utf-8") == "{ not json"


def test_a_key_that_cannot_be_decrypted_counts_as_missing(locked, settings):
    settings.write_text(json.dumps({"gemini_api_key": "dpapi:Zm9yZWlnbg=="}), encoding="utf-8")
    assert config_manager.load_api_keys()["gemini_api_key"] == ""
    assert not config_manager.is_configured()


def test_elsewhere_than_windows_keys_stay_as_they_are(monkeypatch, settings):
    monkeypatch.setattr(secret_store, "AVAILABLE", False)
    config_manager.save_api_keys(GEMINI)
    assert config_manager.get_gemini_key() == GEMINI


@pytest.mark.skipif(os.name != "nt", reason="Windows data protection")
def test_dpapi_round_trip():
    stored = secret_store.protect(GEMINI)
    assert stored.startswith("dpapi:") and GEMINI not in stored
    assert secret_store.protect(stored) == stored, "never locked twice"
    assert secret_store.reveal(stored) == GEMINI
    assert secret_store.reveal(stored[:-8] + "AAAAAAA=") == ""


# ── Keys in logs ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("secret", [
    GEMINI, OPENAI, CLAUDE, "sk_" + "0f" * 24, "ghp_" + "A1" * 18, "github_pat_" + "B2_" * 20,
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVl",
])
def test_every_kind_of_key_is_redacted(secret):
    assert secret not in app_logging.redact(f"provider said no to {secret} today")


@pytest.mark.parametrize("line", [
    "Authorization: Bearer abc.def-ghi",
    "GET https://x.test/v1?key=QWERTYUIOPASDFGH&alt=sse",
    '{"api_key": "QWERTYUIOPASDFGH"}',
    "password=QWERTYUIOPASDFGH",
    "x-goog-api-key: QWERTYUIOPASDFGH",
])
def test_named_secrets_are_redacted(line):
    assert "QWERTYUIOPASDFGH" not in app_logging.redact(line) and "abc.def-ghi" not in app_logging.redact(line)


def test_the_finished_log_line_is_redacted_exceptions_too():
    try:
        raise RuntimeError(f"401 for key {OPENAI}")
    except RuntimeError:
        import sys
        record = logging.LogRecord("t", logging.ERROR, "f", 1, "call failed: %s", (ValueError(CLAUDE),),
                                   sys.exc_info())
    line = app_logging.RedactingFormatter("%(message)s").format(record)
    assert OPENAI not in line and CLAUDE not in line and "call failed" in line and "RuntimeError" in line


def test_ordinary_lines_are_left_alone():
    line = "Opened C:/Users/Sam/Documents/report.txt in 0.4 s (token count 812)"
    assert app_logging.redact(line) == line


# ── What memory keeps ────────────────────────────────────────────────────────

@pytest.mark.parametrize("key, value", [
    ("wifi_password", "sunshine77"),
    ("bank_pin", "4821"),
    ("notes", "my password is hunter2!"),
    ("card", "4111 1111 1111 1111"),
    ("payment", "5500-0000-0000-0004"),
    ("cvv", "123"),
    ("service", OPENAI),
    ("apiKey", "abcd1234abcd1234"),
    ("recovery_phrase", "apple river stone cloud"),
])
def test_passwords_keys_pins_and_card_numbers_are_not_remembered(remembered, key, value):
    assert privacy.sensitive(key, value)
    memory_manager.update_memory({"notes": {key: {"value": value}}})
    assert memory_manager.load_memory()["notes"] == {}
    assert remembered and value not in " ".join(remembered), "the user is told, without the value"
    assert "Not remembered" in memory_manager.remember(key, value)


@pytest.mark.parametrize("key, value", [
    ("favourite_card_game", "Bridge"),
    ("password_manager", "Bitwarden"),
    ("phone", "+91 98765 43210"),
    ("sisters_birthday", "14 March 1998"),
    ("hobby", "I pin recipes to a board"),
    ("order", "1234 5678 9012 3456"),
    ("project", "Token Ring network museum"),
])
def test_ordinary_facts_are_still_remembered(remembered, key, value):
    memory_manager.update_memory({"notes": {key: {"value": value}}})
    assert memory_manager.load_memory()["notes"][key]["value"] == value and not remembered


def test_one_private_value_does_not_lose_the_rest(remembered):
    memory_manager.update_memory({"identity": {"name": {"value": "Sam"}},
                                  "notes": {"bank_pin": {"value": "4821"}, "city": {"value": "Kochi"}}})
    kept = memory_manager.load_memory()
    assert kept["identity"]["name"]["value"] == "Sam" and list(kept["notes"]) == ["city"]


def test_a_private_session_note_is_not_saved(remembered):
    memory_manager.save_session_summary("Set the router password to hunter2 and checked the mail.")
    memory_manager.save_session_summary("Planned the week.")
    assert [s["summary"] for s in memory_manager.load_memory()["sessions"]] == ["Planned the week."]


def test_what_was_saved_before_is_not_sent_along_unasked(remembered):
    memory_manager.restore("wifi_password", "sunshine77", "notes")  # stored by an earlier version
    memory_manager.restore("city", "Kochi", "notes")
    block = memory_manager.format_memory_for_prompt(memory_manager.load_memory())
    assert "Kochi" in block and "sunshine77" not in block
    assert "sunshine77" in memory_manager.search_memory("wifi"), "but it is still there when asked for"


def test_the_model_is_told_that_it_was_not_stored(remembered):
    import main
    from core.genai_provider import get_genai_types
    assistant = SimpleNamespace(ui=Mock())
    call = SimpleNamespace(id="1", name="save_memory", args={"category": "notes", "key": "bank_pin", "value": "4821"})
    import asyncio
    answer = asyncio.run(main.AssistantWorkerLive._execute_tool_impl(assistant, call))
    assert isinstance(answer, get_genai_types().FunctionResponse)
    assert "not stored" in answer.response["result"].lower() and not answer.response.get("silent")
    assert memory_manager.load_memory()["notes"] == {}
