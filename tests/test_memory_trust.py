"""A guess is never passed off as fact, and a correction keeps what it replaced."""
import pytest

from memory import memory_manager


@pytest.fixture(autouse=True)
def memory(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    monkeypatch.setattr(memory_manager, "_trim_notifier", None)


def put(category, key, value, source=""):
    memory_manager.update_memory({category: {key: {"value": value, "source": source}}})


def row(key):
    return next(r for r in memory_manager.all_entries_for_ui() if r["key"] == key)


@pytest.mark.parametrize("category, key", [("preferences", "drink"), ("identity", "city"), ("identity", "pet")])
def test_a_guess_is_marked_wherever_the_model_reads_it(category, key):
    put(category, key, "Kochi", "inferred")
    assert "unconfirmed guess" in memory_manager.format_memory_for_prompt(memory_manager.load_memory())
    assert "unconfirmed guess" in memory_manager.search_memory(key)


def test_what_was_said_is_not_marked():
    put("preferences", "drink", "coffee", "user")
    assert "guess" not in memory_manager.format_memory_for_prompt(memory_manager.load_memory())


def test_a_correction_keeps_the_last_three_values():
    for value in ("tea", "coffee", "juice", "water", "milk"):
        put("preferences", "drink", value, "user")
    assert row("drink")["value"] == "milk"
    assert [old["value"] for old in row("drink")["was"]] == ["coffee", "juice", "water"]
    put("preferences", "drink", "milk", "user")
    assert len(row("drink")["was"]) == 3, "saying it again is not a correction"


def test_confirming_a_guess_makes_it_the_users_own():
    put("preferences", "drink", "coffee", "inferred")
    assert memory_manager.confirm_fact("preferences", "drink")
    assert row("drink")["source"] == "user" and row("drink")["confidence"] == 1.0
    assert not memory_manager.confirm_fact("preferences", "nothing")


def test_an_edit_is_the_users_word_and_refuses_secrets():
    put("preferences", "drink", "coffee", "inferred")
    assert memory_manager.correct_fact("preferences", "drink", "green tea")
    assert (row("drink")["value"], row("drink")["source"]) == ("green tea", "user")
    assert not memory_manager.correct_fact("preferences", "drink", "password is hunter2")
    assert not memory_manager.correct_fact("preferences", "drink", "  ")
    assert not memory_manager.correct_fact("preferences", "nothing", "x")
    assert row("drink")["value"] == "green tea"


def test_forgetting_removes_the_earlier_values_too():
    put("preferences", "drink", "tea", "user")
    put("preferences", "drink", "coffee", "user")
    memory_manager.forget("drink", "preferences")
    assert "tea" not in memory_manager.MEMORY_PATH.read_text(encoding="utf-8")


def test_the_panel_confirms_and_edits(application):
    from PyQt6.QtWidgets import QWidget
    from widgets.memory_sheet import MemorySheet
    put("preferences", "drink", "coffee", "inferred")
    holder = QWidget()
    fact = MemorySheet(holder).facts[0]
    assert not fact.right.isHidden() and "guess" in fact.about.text()
    fact.right.click()
    assert fact.right.isHidden() and row("drink")["source"] == "user"
    fact.edit.click()
    fact.field.setText("green tea")
    fact.save.click()
    assert fact.value.text() == "green tea" and "coffee" in fact.about.text()


@pytest.mark.parametrize("value", ["my token=abcd1234abcd1234", "api key: Zx81-kk_9912aa", "secret = hunter2hunter2"])
def test_a_key_written_inside_a_sentence_is_not_remembered(value):
    put("notes", "setup", value)
    assert memory_manager.all_entries_for_ui() == []


def test_talking_about_tokens_is_still_remembered():
    put("notes", "work", "The token budget meeting is on Friday")
    assert row("work")
