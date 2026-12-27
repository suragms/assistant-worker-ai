"""The engineering tool and its page: reading is free, changing asks."""
import pytest

from actions import engineering
from core import confirm, debugger, health, improve, legacy_policy, observe
from core.workflows import store

SEARCH = {"agent": "research", "tool": "web_search", "parameters": {"query": "x"}}


@pytest.fixture(autouse=True)
def own(tmp_path, monkeypatch):
    for module, name in ((observe, "FILE"), (health, "FILE"), (improve, "FILE"), (store, "FILE"), (store, "RUNS_FILE")):
        monkeypatch.setattr(module, name, tmp_path / f"{module.__name__}-{name}.json")


def run(action, **extra):
    return str(engineering.handle({"action": action, **extra}))


def test_every_action_passes_the_gate_and_answers():
    for action in engineering.TOOL["parameters"]["properties"]["action"]["enum"]:
        assert legacy_policy._reasons_to_ask("engineering", action, {}) is None
    assert "Confirmed" in run("analyse_error", text="KeyError: 'x'")
    assert "No agent step" in run("history")
    assert "Nothing stands out" in run("improvements")
    assert "No AI requests" in run("usage")
    assert "Stored data" in run("health")


@pytest.mark.parametrize("action", ["recover", "apply_improvement", "rollback"])
def test_a_change_waits_for_a_yes_on_screen(action, monkeypatch):
    store.save("news", [{**SEARCH, "id": "s1"}, {**SEARCH, "id": "s2"}])
    if action == "rollback":
        improve.apply("news")
    before = store.find("news")["steps"]
    asked = []
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: asked.append(run) or "[CONFIRMATION_PENDING]")
    assert run(action, name="news").startswith("[CONFIRMATION_PENDING]")
    assert store.find("news")["steps"] == before, "nothing happens before the answer"
    asked[0]()
    assert action == "recover" or store.find("news")["steps"] != before


def test_nothing_to_apply_asks_nothing(monkeypatch):
    monkeypatch.setattr(confirm, "request", lambda *a: pytest.fail("asked"))
    assert "no proposed change" in run("apply_improvement", name="nope")


def test_the_page_checks_analyses_and_rolls_back(monkeypatch):
    from PyQt6.QtWidgets import QApplication

    from widgets import workspace
    QApplication.instance() or QApplication([])
    store.save("news", [{**SEARCH, "id": "s1"}, {**SEARCH, "id": "s2"}])
    page = workspace.Health(None)
    page.refresh()
    page.check()
    assert "Stored data" in page.checks.toPlainText()
    page.error.setPlainText("KeyError: 'x'")
    page.analyse()
    assert debugger.analyse("KeyError: 'x'")["kind"] in page.found.toPlainText()
    page.proposals.setCurrentRow(0)
    page.apply()
    assert len(store.find("news")["steps"]) == 2, "the first press only asks"
    page.apply()
    assert len(store.find("news")["steps"]) == 1
    page.proposals.setCurrentRow(0)
    page.back(), page.back()
    assert len(store.find("news")["steps"]) == 2
