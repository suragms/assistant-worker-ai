"""Phase 11: workflow versions and sharing, meeting action items, decision support,
narrower agents and duplicate files. Only the AI's replies are stand-ins."""
import json

import pytest

from actions import decisions as decision_tool
from actions import workflows
from actions.file_controller import file_controller
from core import confirm, decisions, improve, llm_task, meetings, planner
from core.agents import registry
from core.untrusted import Failed
from core.workflows import store
from core.workflows.templates import TEMPLATES

from tests.test_workflows import screen, step, wait_until  # noqa: F401  (fixture)


def _two():
    return [step("briefing"), step("planner", action="list_tasks")]


# ── workflows ──
def test_replacing_a_workflow_keeps_the_version_before():
    store.save("Morning", _two())
    store.save("Morning", _two())  # the same steps: nothing new to keep
    assert not improve.changed("Morning")
    store.save("Morning", [step("briefing")])
    assert improve.changed("Morning")
    improve.rollback("Morning")
    assert len(store.find("Morning")["steps"]) == 2


def test_a_workflow_is_exported_and_imported_without_its_schedule(tmp_path):
    store.save("Morning", _two(), description="Start", schedule={"every": "day", "at": "08:00"})
    path = store.export("Morning", tmp_path)
    assert path.parent == tmp_path and store.export("Morning", tmp_path) != path  # never replaced
    store.remove("Morning")
    saved = store.import_file(path)
    assert saved["name"] == "Morning" and saved["schedule"] is None and len(saved["steps"]) == 2
    assert store.import_file(path)["name"] == "Morning (2)"  # an existing one is not overwritten


@pytest.mark.parametrize("body", [
    "not json", "[]", '{"name": "x"}',
    json.dumps({"name": "x", "steps": [{"tool": "send_message", "parameters": {"receiver": "a"}}]}),
    json.dumps({"name": "x", "steps": [{"tool": "file_controller", "agent": "files",
                                        "parameters": {"action": "delete", "path": "a"}}]}),
])
def test_an_imported_file_cannot_bring_what_no_agent_may_do(tmp_path, body):
    path = tmp_path / "w.json"
    path.write_text(body)
    with pytest.raises(store.WorkflowError):
        store.import_file(path)
    assert store.all_workflows() == []


def test_the_workflow_tool_exports_and_imports(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "export_folder", lambda: tmp_path)
    store.save("Morning", _two())
    said = workflows.handle({"action": "export", "name": "Morning"})
    path = next(tmp_path.glob("*.json"))
    assert str(path) in said
    store.remove("Morning")
    assert "Morning" in workflows.handle({"action": "import", "file": str(path)})


@pytest.mark.parametrize("name", ["repository health check", "development release checklist", "software testing"])
def test_the_new_templates_are_valid(name):
    assert store.save(name, TEMPLATES[name]["steps"])["steps"]


# ── meetings ──
TRANSCRIPT = """Ana: We ship on Friday, that is decided for the whole team.
Ben: I will write the release notes before Thursday evening.
Ana: Someone should look at the slow login page soon."""


def _ai(monkeypatch, reply):
    monkeypatch.setattr(llm_task, "ask_json", lambda prompt, **kw: (reply, "stand-in"))


def test_only_action_items_the_transcript_really_says_are_kept(monkeypatch):
    _ai(monkeypatch, {
        "actions": [
            {"task": "Write the release notes", "owner": "Ben", "due": "2026-03-12",
             "quote": "I will write the release notes before Thursday"},
            {"task": "Buy a server", "owner": "Ana", "due": "", "quote": "we should buy a new server today"},
            {"task": "Look at the login page", "owner": "", "due": "soon",
             "quote": "look at the slow login page"}],
        "decisions": [{"text": "Ship on Friday", "quote": "We ship on Friday, that is decided"}]})
    found = meetings.extract(TRANSCRIPT)
    assert [a["task"] for a in found["actions"]] == ["Write the release notes", "Look at the login page"]
    assert found["actions"][1]["due"] == ""  # "soon" is not a date
    assert found["decisions"] == ["Ship on Friday"] and found["dropped"] == 1
    assert "Buy a server" not in meetings.describe(found)


def test_meeting_tasks_are_added_only_after_a_yes(monkeypatch, screen):  # noqa: F811
    _ai(monkeypatch, {"actions": [{"task": "Write the release notes", "owner": "Ben", "due": "",
                                   "quote": "I will write the release notes"}], "decisions": []})
    asked = meetings.offer_tasks(meetings.extract(TRANSCRIPT))
    assert screen and "Write the release notes" in screen[0][1] and "confirmation_pending" in asked.lower()
    assert planner.open_tasks() == []
    confirm.resolve(True)
    assert wait_until(lambda: planner.open_tasks())
    assert planner.open_tasks()[0]["text"] == "Write the release notes (Ben)"


# ── decisions ──
REPLY = {
    "objective": "Choose where to keep the shop's data",
    "constraints": ["one developer"],
    "facts": [{"claim": "The shop has a single user at a time", "quote": "only one person uses the shop app"},
              {"claim": "Sales doubled last year", "quote": "sales doubled during the last year"}],
    "options": [{"name": "SQLite", "for": ["no server"], "against": ["one writer"], "risks": ["file corruption"]},
                {"name": "PostgreSQL", "for": ["many writers"], "against": ["a server to run"], "risks": []}],
    "recommendation": {"option": "SQLite", "why": "one user and no operations work"},
}


def test_a_recommendation_is_kept_apart_from_confirmed_facts(monkeypatch):
    _ai(monkeypatch, REPLY)
    entry = decisions.analyse("Which database for the shop?", "only one person uses the shop app today")
    assert [f["claim"] for f in entry["facts"]] == ["The shop has a single user at a time"]
    assert entry["assumed"] == ["Sales doubled last year"]  # not in the evidence, so not a fact
    said = decisions.describe(entry)
    assert "Recommendation" in said and "not a confirmed fact" in said and "one writer" in said
    assert decisions.history()[0]["id"] == entry["id"] and decisions.history()[0]["chosen"] == ""
    decisions.choose(entry["id"], "postgresql")
    assert decisions.history()[0]["chosen"] == "PostgreSQL"
    with pytest.raises(decisions.DecisionError):
        decisions.choose(entry["id"], "MongoDB")
    decisions.remove(entry["id"])
    assert decisions.history() == []


def test_a_recommendation_for_an_option_nobody_listed_is_not_passed_on(monkeypatch):
    _ai(monkeypatch, {**REPLY, "recommendation": {"option": "Oracle", "why": "x"}})
    assert decisions.analyse("Which database?")["recommendation"] == {}
    _ai(monkeypatch, {"options": []})
    with pytest.raises(decisions.DecisionError):
        decisions.analyse("Which database?")


def test_the_decision_tool_and_search(monkeypatch):
    from core.knowledge import recall
    _ai(monkeypatch, REPLY)
    said = decision_tool.handle({"action": "analyse", "question": "Which database for the shop?"})
    assert "SQLite" in said
    assert "Which database" in decision_tool.handle({"action": "list"})
    assert any(h.kind == "decision" for h in recall.search("database shop", config={}))
    assert isinstance(decision_tool.handle({"action": "show", "id": "nope"}), Failed)


# ── agents ──
def test_the_reviewer_only_looks_and_the_tester_only_tests():
    assert registry.may("reviewer", "coding", {"action": "review"})
    for change in ("task", "test", "commit", "push", "undo_change"):
        assert not registry.may("reviewer", "coding", {"action": change})
    assert registry.may("qa", "coding", {"action": "test"})
    assert not registry.may("qa", "coding", {"action": "task"})


# ── duplicate files ──
def test_identical_files_are_listed_and_none_is_touched(tmp_path, monkeypatch):
    from actions import file_controller as files
    monkeypatch.setattr(files, "_is_safe_path", lambda path: True, raising=False)
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("same words")
    (tmp_path / "sub" / "b.txt").write_text("same words")
    (tmp_path / "c.txt").write_text("other words")
    (tmp_path / "empty1").write_text("")
    (tmp_path / "empty2").write_text("")
    said = file_controller({"action": "duplicates", "path": str(tmp_path)})
    assert "a.txt" in said and "b.txt" in said and "c.txt" not in said and "empty1" not in said
    assert len(list(tmp_path.rglob("*.txt"))) == 3


# ── command center ──
@pytest.fixture
def window(qapp):
    from widgets import workspace as ws
    found = ws.Workspace()
    yield found
    found.close()


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _page(window, name):
    return next(p for p in window.pages if p.name == name)


def test_the_team_page_shows_what_each_agent_may_do(window):
    team = _page(window, "Team")
    team.refresh()
    names = [team.list.item(i).text() for i in range(team.list.count())]
    assert len(names) == len(registry.AGENTS)
    team.list.setCurrentRow(list(registry.AGENTS).index("reviewer"))
    said = team.view.toPlainText()
    assert "review" in said and "push" not in said


def test_the_decisions_page_records_a_choice_and_removes_in_two_presses(window, monkeypatch):
    _ai(monkeypatch, REPLY)
    entry = decisions.analyse("Which database?")
    page = _page(window, "Decisions")
    page.refresh()
    page.list.setCurrentRow(0)
    assert "Recommendation" in page.view.toPlainText()
    page.option.setText("sqlite")
    page.choose()
    assert decisions.find(entry["id"])["chosen"] == "SQLite"
    page.list.setCurrentRow(0)
    page.delete()
    assert decisions.history()
    page.delete()
    assert decisions.history() == []


def test_a_workflow_is_exported_and_imported_from_its_page(window, tmp_path, monkeypatch):
    from widgets import workspace as ws
    monkeypatch.setattr(store, "export_folder", lambda: tmp_path)
    store.save("Morning", _two())
    flows = _page(window, "Workflows")
    flows.refresh()
    flows.list.setCurrentRow(0)
    flows.export()
    path = next(tmp_path.glob("*.json"))
    store.remove("Morning")
    monkeypatch.setattr(ws.QFileDialog, "getOpenFileName", lambda *a, **k: (str(path), ""))
    flows.import_one()
    assert store.find("Morning")["schedule"] is None


def test_a_yes_adds_the_tasks_that_were_shown_even_if_another_meeting_was_read_since(monkeypatch, screen):  # noqa: F811
    found = {"actions": [{"task": "Shown task", "owner": "", "due": ""}], "decisions": [], "dropped": 0}
    meetings.offer_tasks(found)
    found.clear()  # the tool keeps one dictionary and refills it for the next meeting
    found.update(actions=[{"task": "Never shown", "owner": "", "due": ""}])
    confirm.resolve(True)
    assert wait_until(lambda: planner.open_tasks())
    assert [t["text"] for t in planner.open_tasks()] == ["Shown task"]
