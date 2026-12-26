"""The personal tool: job comparison, data ownership, and what it may do without asking."""
import json
import os

import pytest

from actions import personal
from core import career, confirm, data_control, goals, insights, legacy_policy, planner, secret_store
from core.agents import orchestrator, registry
from core.knowledge import projects
from core.providers import history
from core.untrusted import Failed
from memory import memory_manager


@pytest.fixture(autouse=True)
def own_data(tmp_path, monkeypatch):
    """Every store this module deletes or rewrites lives in the test's own folder."""
    from core import jobs
    for module, attr in data_control.STORES.values():
        monkeypatch.setattr(__import__(module, fromlist=[attr]), attr, tmp_path / f"{module}.{attr}.json")
    monkeypatch.setattr(jobs, "_manager", jobs.JobManager(tmp_path / "jobs.json"))
    monkeypatch.setattr(history, "clear", lambda: "cleared")


def test_a_job_is_compared_with_what_was_said_not_guessed(tmp_path):
    memory_manager.remember("python", "five years", "skills")
    memory_manager.update_memory({"skills": {"kubernetes": {"value": "expert", "source": "inferred"}}})
    folder = tmp_path / "svc"
    folder.mkdir()
    (folder / "main.go").write_text("package main", encoding="utf-8")
    projects.add("svc", str(folder))
    said = career.compare("We need Python, Go, Kubernetes and Java. Good JavaScripting is not a skill.")
    assert "- Python: five years" in said
    assert "Go: in your project svc" in said and "confirm before claiming" in said
    assert "Not in your profile: Java, Kubernetes" in said, "a guess is not a skill"
    assert "JavaScript" not in said
    assert "nothing to compare" in career.compare("We want a friendly person who likes to go outside")


def test_the_profile_keeps_guesses_apart():
    memory_manager.remember("job", "developer", "identity")
    memory_manager.update_memory({"preferences": {"editor": {"value": "vim", "source": "inferred"}}})
    said = insights.profile()
    confirmed, guessed = said.split("Guesses, not confirmed")
    assert "developer" in confirmed and "vim" not in confirmed and "vim" in guessed


def test_progress_counts_what_happened():
    planner.set_done(planner.add_task("a")["id"])
    planner.add_task("b", due="2000-01-01")
    said = insights.progress()
    assert "1 finished in the last 7 days, 1 open, 1 overdue" in said and "Time spent is not tracked" in said


def test_an_export_holds_every_store_that_has_something(tmp_path):
    planner.add_task("a task")
    goals.add("a goal")
    memory_manager.remember("city", "Kochi", "identity")
    data = json.loads(data_control.export(tmp_path / "out").read_text(encoding="utf-8"))["data"]
    assert {"planner", "goals", "memory"} <= set(data)
    assert not {"connections", "api_keys", "embeddings"} & set(data)


def test_delete_asks_on_screen_and_then_removes_everything(tmp_path, monkeypatch):
    planner.add_task("a task")
    goals.add("a goal")
    memory_manager.remember("city", "Kochi", "identity")
    asked = []
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: asked.append(run) or "waiting")
    personal.manage({"action": "delete_data"})
    assert goals.all_goals(), "nothing goes before the button"
    assert "Removed" in asked[0]()
    assert goals.all_goals() == [] and planner.items("tasks") == []
    assert memory_manager.all_entries_for_ui() == []


def test_a_backup_is_only_restored_after_the_button(tmp_path, monkeypatch):
    monkeypatch.setattr(secret_store, "AVAILABLE", True)
    monkeypatch.setattr(secret_store, "protect", lambda v: secret_store.PREFIX + v[::-1])
    monkeypatch.setattr(secret_store, "reveal", lambda v: v[len(secret_store.PREFIX):][::-1])
    goals.add("keep me")
    path = data_control.backup(tmp_path / "out")
    assert "keep me" not in path.read_text(encoding="ascii")
    goals.remove("keep me")
    asked = []
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: asked.append(run) or "waiting")
    personal.manage({"action": "restore", "file": str(path)})
    assert goals.all_goals() == []
    asked[0]()
    assert goals.find("keep me")
    bad = tmp_path / "bad.awbackup"
    bad.write_text("dpapi:nonsense", encoding="ascii")
    assert isinstance(personal.manage({"action": "restore", "file": str(bad)}), Failed)
    assert len(asked) == 1, "a file that cannot be read is never offered"


@pytest.mark.skipif(os.name != "nt", reason="Windows encryption")
def test_a_backup_round_trips_with_windows_encryption(tmp_path):
    goals.add("secret goal" * 2000)
    path = data_control.backup(tmp_path)
    assert "secret goal" not in path.read_text(encoding="ascii")
    assert data_control.read_backup(path)["goals"]["goals"][0]["title"].startswith("secret goal")


@pytest.mark.skipif(os.name == "nt", reason="elsewhere than Windows")
def test_no_unencrypted_backup_is_made():
    assert isinstance(personal.manage({"action": "backup"}), Failed)


def test_the_gate_and_the_agents_know_the_tool():
    for action in personal.TOOL["parameters"]["properties"]["action"]["enum"]:
        asks = legacy_policy._reasons_to_ask("personal", action, {"action": action}) is not None
        assert asks == (action == "export_data"), action
    assert registry.may("planning", "personal", {"action": "week"})
    for action in ("delete_data", "restore", "export_data", "backup"):
        assert not any(registry.may(a, "personal", {"action": action}) for a in registry.AGENTS), action
    assert "personal" in orchestrator._PRIVATE


def test_the_new_workflows_can_be_saved():
    from core.workflows import store, templates
    for name in ("daily startup", "project review", "professional opportunity"):
        assert store.checked_steps(templates.TEMPLATES[name]["steps"])


def test_a_task_can_be_given_a_new_date():
    from actions.planner import planner as tool
    planner.add_task("send invoice")
    assert "Changed" in tool({"action": "set_due", "text": "invoice", "due": "2099-04-01"})
    assert planner.items("tasks")[0]["due"] == "2099-04-01"


def test_nothing_deleted_comes_back_with_undo():
    from core import undo
    undo.push_undo("deleted task 'x'", lambda: "Put back 'x'.")
    data_control.delete_all()
    assert not undo.can_undo()
