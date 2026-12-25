"""Memory: what matters comes first, what has passed is left out, one fact is kept once,
and the user can take a copy of it or have it forgotten."""
import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core import confirm, undo
from core.providers import history
from memory import memory_manager


@pytest.fixture
def memory(monkeypatch, tmp_path):
    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    monkeypatch.setattr(memory_manager, "_trim_notifier", None)
    monkeypatch.setattr(history, "HISTORY_FILE", tmp_path / "chat.json")
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    undo.clear()
    yield tmp_path
    undo.clear()


def put(category, key, value, **extra):
    memory_manager.update_memory({category: {key: {"value": value, **extra}}})


def stored(category):
    return memory_manager.load_memory()[category]


def prompt():
    return memory_manager.format_memory_for_prompt(memory_manager.load_memory())


def test_old_memory_file_still_loads(memory):
    (memory / "long_term.json").write_text(json.dumps({
        "identity": {"name": {"value": "Sam", "updated": "2024-02-01"}},
        "notes": {"tea": "green"},  # the first versions stored plain text
        "sessions": [{"date": "2024-02-01", "summary": "Planned a trip."}],
        "monitors": {"python": {"topic": "Python", "added": "2024-02-01"}}}), encoding="utf-8")
    assert "Name: Sam" in prompt() and "green" in memory_manager.search_memory("tea")
    put("notes", "desk", "by the window")
    data = memory_manager.load_memory()
    assert data["notes"]["tea"] == "green" and data["sessions"][0]["summary"] == "Planned a trip."
    assert data["monitors"]["python"]["topic"] == "Python"
    assert not list(memory.glob("*.damaged-*"))


def test_important_facts_come_first(memory):
    put("preferences", "allergy", "peanuts", important=True)
    data = memory_manager.load_memory()
    data["preferences"]["allergy"]["updated"] = "2000-01-01"  # the oldest of all
    for n in range(12):
        data["preferences"][f"liking{n}"] = {"value": f"thing {n}", "updated": "2026-01-01"}
    memory_manager.save_memory(data)
    shown = prompt()
    assert "Allergy: peanuts" in shown and shown.index("peanuts") < shown.index("thing ")


def test_important_facts_are_the_last_to_be_trimmed(memory, monkeypatch):
    put("preferences", "allergy", "peanuts", important=True)
    data = memory_manager.load_memory()
    data["preferences"]["allergy"]["updated"] = "2000-01-01"
    data["notes"]["filler"] = {"value": "x" * 300, "updated": "2026-01-01"}
    monkeypatch.setattr(memory_manager, "MEMORY_MAX_CHARS", 250)
    memory_manager.save_memory(data)
    assert "allergy" in stored("preferences") and "filler" not in stored("notes")


def test_being_important_is_not_lost_when_the_value_changes(memory):
    put("preferences", "allergy", "peanuts", important=True)
    put("preferences", "allergy", "peanuts and shellfish")
    assert stored("preferences")["allergy"]["important"] is True


def test_a_fact_is_left_out_once_it_has_passed(memory):
    put("wishes", "dentist", "appointment on Friday", expires="2000-01-01")
    put("wishes", "holiday", "in Goa", expires="2999-12-31")
    put("wishes", "garden", "plant basil", expires="next week")  # not a date: the fact is kept for good
    assert "Friday" not in prompt() and "Friday" not in memory_manager.search_memory("dentist")
    assert "Goa" in prompt() and "basil" in prompt() and "expires" not in stored("wishes")["garden"]
    rows = {row["key"]: row for row in memory_manager.all_entries_for_ui()}
    assert rows["dentist"]["expired"] and not rows["holiday"]["expired"], "the user still sees it, to remove it"


def test_a_new_value_does_not_inherit_the_old_expiry(memory):
    put("wishes", "dentist", "appointment on Friday", expires="2000-01-01")
    put("wishes", "dentist", "Dr Rao, every six months")
    assert "expires" not in stored("wishes")["dentist"] and "Dr Rao" in prompt()


def test_the_same_fact_is_kept_once(memory):
    put("preferences", "favorite_food", "Pizza")
    put("preferences", "fav_food", "pizza.")
    put("notes", "favourite_foods", "PIZZA")
    assert list(stored("preferences")) == ["favorite_food"] and stored("notes") == {}


@pytest.mark.parametrize("first, second", [("sister_name", "daughter_name"), ("name", "pet_name"),
                                           ("favorite_food", "pet_food")])
def test_different_facts_with_the_same_value_are_both_kept(memory, first, second):
    put("relationships", first, "Ayse")
    put("relationships", second, "Ayse")
    assert sorted(stored("relationships")) == sorted([first, second])


@pytest.mark.parametrize("question, found", [("work", "nurse"), ("family", "Ayse"), ("where does she live", "Kochi"),
                                             ("job", "nurse")])
def test_recall_finds_related_words(memory, question, found):
    put("identity", "job", "nurse")
    put("identity", "city", "Kochi")
    put("relationships", "sister_name", "Ayse")
    assert found in memory_manager.search_memory(question)


def test_an_exact_match_comes_before_a_related_one(memory):
    put("identity", "occupation_note", "works nights")
    put("identity", "job", "nurse")
    lines = memory_manager.search_memory("job").splitlines()[1:]
    assert lines[0].startswith("identity/job")


def test_a_copy_holds_everything_and_never_overwrites(memory):
    put("identity", "name", "Sam")
    memory_manager.save_session_summary("Planned the week.")
    first, second = memory_manager.export_memory(), memory_manager.export_memory()
    assert first != second and first.parent == memory / "home" / "Documents"
    copy = json.loads(first.read_text(encoding="utf-8"))
    assert copy["facts"]["identity"]["name"]["value"] == "Sam"
    assert copy["sessions"][0]["summary"] == "Planned the week."


def test_forget_everything_removes_facts_notes_and_damaged_copies(memory):
    put("identity", "name", "Sam")
    memory_manager.save_session_summary("Planned the week.")
    data = memory_manager.load_memory()
    data["monitors"] = {"python": {"topic": "Python"}}
    memory_manager.save_memory(data)
    (memory / "long_term.damaged-20260101-000000-000000.json").write_text('{"identity":', encoding="utf-8")
    assert memory_manager.forget_all() == 1
    data = memory_manager.load_memory()
    assert data["identity"] == {} and data.get("sessions", []) == [] and data["monitors"]
    assert not list(memory.glob("*.damaged-*")) and (memory / "long_term.json").exists()


# ── By voice and by typing ───────────────────────────────────────────────────

def assistant():
    from main import AssistantWorkerLive
    live = AssistantWorkerLive.__new__(AssistantWorkerLive)
    live.ui, live.speak = Mock(), Mock()
    live._action_registry = SimpleNamespace(has=lambda name: False, scheduling=lambda name: None)
    live._plugin_registry = SimpleNamespace(has=lambda name: False, scheduling=lambda name: None)
    return live


def call(name, **args):
    response = asyncio.run(assistant()._execute_tool_impl(SimpleNamespace(id="1", name=name, args=args)))
    return response.response["result"]


@pytest.fixture
def asked(monkeypatch):
    shown = []
    for name in ("_pending", "_show_cb", "_hide_cb", "_log_cb", "_done_cb"):
        monkeypatch.setattr(confirm, name, None)
    finished = threading.Event()
    confirm.bind(lambda title, detail: shown.append(title), lambda: None, done=lambda *_: finished.set())
    return SimpleNamespace(shown=shown, finished=finished)


def test_the_tool_to_manage_memory_is_offered():
    import main
    [tool] = [d for d in main.TOOL_DECLARATIONS if d["name"] == "manage_memory"]
    assert set(tool["parameters"]["properties"]["action"]["enum"]) == {"forget", "forget_everything", "export"}


def test_what_the_model_saves_keeps_its_flags(memory):
    call("save_memory", category="preferences", key="allergy", value="peanuts", important=True)
    call("save_memory", category="wishes", key="trip", value="Goa", expires="2999-12-31")
    assert stored("preferences")["allergy"]["important"] is True
    assert stored("wishes")["trip"]["expires"] == "2999-12-31"


def test_one_fact_is_forgotten_by_its_words_and_can_be_taken_back(memory, asked):
    put("preferences", "favorite_food", "pizza", important=True)
    put("preferences", "favorite_drink", "tea")
    assert "Forgotten" in call("manage_memory", action="forget", query="favorite food")
    assert list(stored("preferences")) == ["favorite_drink"] and not asked.shown
    undo.undo_last()
    assert stored("preferences")["favorite_food"]["important"] is True


def test_when_several_facts_fit_nothing_is_removed(memory):
    put("preferences", "favorite_food", "pizza")
    put("preferences", "favorite_drink", "tea")
    reply = call("manage_memory", action="forget", query="favorite")
    assert "favorite_food" in reply and "favorite_drink" in reply
    assert len(stored("preferences")) == 2


def test_forgetting_everything_waits_for_the_button(memory, asked):
    put("identity", "name", "Sam")
    history.save(["gemini"], [["hello", "hi"]], history.epoch)
    reply = call("manage_memory", action="forget_everything")
    assert asked.shown and "Forget everything" in asked.shown[0] and "CONFIRMATION_PENDING" in reply
    assert stored("identity"), "nothing is removed before Allow"
    confirm.resolve(True)
    assert asked.finished.wait(10)
    assert stored("identity") == {} and history.load(["gemini"]) == []


def test_a_copy_can_be_asked_for(memory):
    put("identity", "name", "Sam")
    reply = call("manage_memory", action="export")
    [copy] = (memory / "home" / "Documents").glob("AssistantWorker-memory-*.json")
    assert str(copy) in reply and "Sam" not in reply, "the facts themselves are not read back"


# ── From the panel ───────────────────────────────────────────────────────────

@pytest.fixture
def panel(memory):
    from PyQt6.QtWidgets import QApplication, QWidget
    from widgets.memory_sheet import MemorySheet
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(700, 600)

    def make():
        return MemorySheet(parent)
    yield make
    parent.deleteLater()
    app.processEvents()


def buttons(sheet):
    from PyQt6.QtWidgets import QPushButton
    return {b.text(): b for b in sheet.findChildren(QPushButton) if b.text()}


def test_the_panel_undo_puts_back_everything_about_a_fact(memory, panel):
    put("wishes", "trip", "Goa", important=True, expires="2999-12-31")
    sheet = panel()
    sheet.facts[0].drop.click()
    assert stored("wishes") == {}
    sheet.facts[0].back.click()
    assert stored("wishes")["trip"]["important"] is True
    assert stored("wishes")["trip"]["expires"] == "2999-12-31"


def test_an_undo_that_cannot_be_written_is_said_and_can_be_tried_again(memory, panel, monkeypatch):
    put("wishes", "trip", "Goa")
    sheet = panel()
    sheet.facts[0].drop.click()
    write = memory_manager.safe_store.write_json
    monkeypatch.setattr(memory_manager.safe_store, "write_json", Mock(side_effect=OSError("disk full")))
    sheet.facts[0]._remember()
    assert sheet.facts[0].title.text() == "Trip could not be brought back."
    assert not sheet.facts[0].back.isHidden() and stored("wishes") == {}
    monkeypatch.setattr(memory_manager.safe_store, "write_json", write)
    sheet.facts[0].back.click()
    assert stored("wishes")["trip"]["value"] == "Goa"


def test_the_panel_asks_twice_before_forgetting_everything(memory, panel):
    put("identity", "name", "Sam")
    sheet = panel()
    buttons(sheet)["Forget everything"].click()
    assert stored("identity"), "one click removes nothing"
    buttons(sheet)["Yes, forget everything"].click()
    assert stored("identity") == {}
    assert "forgotten" in sheet.said.text().lower()


def test_the_panel_saves_a_copy(memory, panel):
    put("identity", "name", "Sam")
    sheet = panel()
    buttons(sheet)["Save a copy"].click()
    [copy] = (memory / "home" / "Documents").glob("AssistantWorker-memory-*.json")
    assert str(copy) in sheet.said.text()


def test_recall_stays_quick_with_a_full_memory(memory):
    data = memory_manager.load_memory()
    for n in range(500):
        data["notes"][f"note_{n}"] = {"value": f"something worth keeping number {n}", "updated": "2026-01-01"}
    memory_manager.save_memory(data)
    started = time.perf_counter()
    for _ in range(20):
        memory_manager.search_memory("keeping 250")
    assert (time.perf_counter() - started) / 20 < .25, "a file and a scan; no database needed"
