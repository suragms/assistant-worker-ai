"""The workspace window over the real stores: it shows what is there and its buttons do what they say."""
import time

import pytest
from PyQt6 import sip
from PyQt6.QtWidgets import QPushButton

from core import confirm, jobs, notifications
from core.knowledge import conversations, projects
from core.research import history
from core.workflows import store
from widgets import workspace as ws


@pytest.fixture
def window(monkeypatch, tmp_path, application):
    if application is None:
        pytest.skip("No display to draw with")
    monkeypatch.setattr("memory.config_manager.CONFIG_FILE", tmp_path / "api_keys.json")  # never the user's
    monkeypatch.setattr(jobs, "_manager", jobs.JobManager(), raising=False)
    made = ws.Workspace()
    made.show()
    yield made
    if not sip.isdeleted(made):  # a test may have closed it
        made.close()


def page(window, kind):
    found = next(p for p in window.pages if isinstance(p, kind))
    window.nav.setCurrentRow(window.pages.index(found))
    return found


def rows(listing):
    return [listing.item(i).text() for i in range(listing.count())]


def test_every_area_opens_with_nothing_saved(window, application):
    for number in range(window.nav.count()):
        window.nav.setCurrentRow(number)
        application.processEvents()
    assert [window.nav.item(i).text() for i in range(window.nav.count())] == [p.name for p in window.pages]


def test_running_work_is_shown_and_can_be_stopped(window):
    def work(job):
        job.progress("Reading the second source")
        for _ in range(500):
            job.check()
            time.sleep(.01)

    job = jobs.get_manager().start("x", "Long job", work)
    while not job.steps:
        time.sleep(.01)
    activity = page(window, ws.Activity)
    activity.refresh()
    assert rows(activity.list)[0] == "Long job — running: Reading the second source"
    activity.list.setCurrentRow(0)
    assert "Reading the second source" in activity.detail.toPlainText()
    activity.cancel()
    assert job.ended.wait(5) and job.state == "cancelled"


def test_reports_are_shown_as_plain_text(window):
    history.add("What is SQLite?", "s", "# Report\n<img src=x onerror=alert(1)>", 2)
    research = page(window, ws.Research)
    research.list.setCurrentRow(0)
    assert "<img src=x" in research.view.toPlainText()


def test_forgetting_a_project_takes_two_presses(window, tmp_path):
    projects.add("shop", str(tmp_path))
    code = page(window, ws.Code)
    code.list.setCurrentRow(0)
    code.forget()
    assert projects.current() and "again" in code.status.text()
    code.forget()
    assert projects.all_projects() == [] and tmp_path.exists()


def test_a_ready_made_workflow_is_added_and_scheduled(window):
    flows = page(window, ws.Workflows)
    flows.templates.setCurrentRow(1)
    flows.add()
    flows.list.setCurrentRow(0)
    flows.time.setText("08:30")
    flows.schedule("weekday")
    assert store.all_workflows()[0]["schedule"] == {"every": "weekday", "at": "08:30"}
    flows.list.setCurrentRow(0)
    flows.schedule("")
    assert store.all_workflows()[0]["schedule"] is None


def test_notes_and_settings(window):
    conversations.add("We chose SQLite for the shop app.")
    memory = page(window, ws.Memory)
    memory.list.setCurrentRow(0)
    memory.forget()
    memory.forget()
    assert conversations.all_notes() == []
    settings = page(window, ws.Settings)
    from memory.config_manager import load_api_keys
    assert not settings.switches["voice_barge_in"].isChecked()
    settings.switches["voice_barge_in"].setChecked(True)
    assert load_api_keys()["voice_barge_in"] is True
    settings.quiet_start.setText("23:00")
    settings.quiet_end.setText("07:00")
    settings.save_quiet()
    assert notifications.settings()["quiet_start"] == "23:00"
    settings.quiet_start.setText("late")
    settings.save_quiet()
    assert "did not work" in settings.status.text()


def settle(application, until, seconds=5):
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        application.processEvents()
        time.sleep(.01)
    assert until()


def test_the_day_is_shown_without_blocking(window, application):
    today = page(window, ws.Today)
    settle(application, lambda: "No open tasks" in today.view.toPlainText())
    today.views["Priorities"].click()
    settle(application, lambda: "Nothing is waiting" in today.view.toPlainText())


def test_an_account_is_connected_checked_and_disconnected_from_the_page(window, application, monkeypatch):
    from core.integrations import manager
    from tests import fake_services
    fake = fake_services.install(monkeypatch)
    fake.on("GET", "api.github.com/user", {"login": "octo"})
    services = page(window, ws.Services)
    services.list.setCurrentRow(list(manager.accounts()).index("github"))
    assert services.token.isVisibleTo(services) and not services.client_secret.isVisibleTo(services)
    assert not services.sign_in.isVisibleTo(services) and not services.check.isEnabled()
    services.token.setText("example-token")
    services.with_token.click()
    settle(application, lambda: "Connected as octo" in services.status.text())
    assert manager.level("github") == "read" and services.token.text() == ""
    assert "connected as octo" in services.list.item(services.list.currentRow()).text()
    assert "example-token" not in services.log.toPlainText() and "github" in services.log.toPlainText()
    services.check.click()
    settle(application, lambda: "Working" in services.status.text() and not services.busy)
    services.remove.click()
    assert manager.connected("github"), "the first press only asks"
    services.remove.click()
    settle(application, lambda: not manager.connected("github") and not services.busy)


def test_a_waiting_question_is_shown_in_the_workspace(window, application):
    from tests import fake_services
    screen = fake_services.Screen()
    try:
        confirm.request("x", "Gmail: send", "To: a@example.com", lambda: "sent")
        window._tick()
        assert window.question.isVisibleTo(window) and "Gmail: send" in window.asked.text()
        confirm.resolve(False)
        window._tick()
        assert not window.question.isVisibleTo(window)
    finally:
        screen.restore()


def test_an_unfinished_run_is_listed_and_finished(window, application, monkeypatch):
    from core.agents import checkpoint, orchestrator
    monkeypatch.setattr(orchestrator, "_tool_runner", lambda name, parameters: "found")
    steps = orchestrator.parse([{"id": "s1", "agent": "research", "tool": "web_search", "parameters": {"query": "q"}}])
    checkpoint.save("abc", "Look it up", steps)
    activity = page(window, ws.Activity)
    activity.refresh()
    assert "Look it up — 0 of 1 steps done" in rows(activity.left)[0]
    activity.left.setCurrentRow(0)
    activity.finish()
    settle(application, lambda: not checkpoint.unfinished())


def test_an_answer_for_a_closed_window_is_dropped(window, application, monkeypatch):
    import threading

    from PyQt6.QtCore import QCoreApplication, QEvent
    errors, release, sent = [], threading.Event(), threading.Event()
    monkeypatch.setattr("sys.excepthook", lambda *args: errors.append(args))  # instead of ending the process
    today = page(window, ws.Today)
    settle(application, lambda: not today.busy)
    tell = today.tell
    monkeypatch.setattr(today, "tell", lambda *a: (tell(*a), sent.set()))
    today.background(lambda: release.wait(5) and "late", today.view.setPlainText)
    release.set()
    assert sent.wait(5)  # the answer is queued for the window's thread
    window.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    application.processEvents()
    assert sip.isdeleted(today) and not errors


def test_the_system_page_shows_health_and_saves_it(window, application, monkeypatch, tmp_path):
    from PyQt6.QtWidgets import QFileDialog
    monkeypatch.setattr("core.providers.health.check", lambda config: (False, "No key."))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "d.txt"), ""))
    system = page(window, ws.System)
    settle(application, lambda: "## Application" in system.view.toPlainText())
    next(b for b in system.findChildren(QPushButton) if b.text() == "Check the AI provider").click()
    settle(application, lambda: "Not working. No key." in system.status.text())
    next(b for b in system.findChildren(QPushButton) if b.text().startswith("Save diagnostics")).click()
    settle(application, lambda: (tmp_path / "d.txt").exists() and not system.busy)


def test_preferences_are_approved_only_from_the_intelligence_page(window, application):
    from core import feedback
    feedback.propose("Keep answers short")
    feedback.outcome("research", True)
    shown = page(window, ws.Intelligence)
    shown.refresh()
    assert "Keep answers short" in shown.wishes.item(0).text() and "waiting" in shown.wishes.item(0).text()
    assert any("research" in shown.agents.item(i).text() and "1 done" in shown.agents.item(i).text()
               for i in range(shown.agents.count()))
    shown.approve.click()
    assert feedback.for_prompt() == "", "nothing chosen, nothing approved"
    shown.wishes.setCurrentRow(0)
    shown.approve.click()
    assert "Keep answers short" in feedback.for_prompt()
    shown.note.setText("That summary was wrong")
    shown.bad.click()
    assert feedback.history()[0]["rating"] == -1 and shown.note.text() == ""
    shown.drop.click()
    shown.drop.click()
    assert feedback.preferences() == []


def test_the_screen_page_shows_and_controls_what_is_looked_at(window, application, monkeypatch):
    from core import agent_runtime
    from core.knowledge import screen_notes
    from core.providers import usage
    from core.screen_context import ScreenContext, ScreenContextEngine, ScreenScope

    class Provider:
        def observe(self, scope, policy, screenshot=False):
            return ScreenContext(active_process="code.exe")

    screen = ScreenContextEngine(Provider())
    screen.set_scope(ScreenScope.WINDOW)
    screen.observe(force=True)
    monkeypatch.setattr(agent_runtime, "get_runtime", lambda: type("R", (), {"screen": screen})())
    screen_notes.add("code.exe", "Restart the language server")
    usage.record("claude", {"input_tokens": 5, "output_tokens": 2})

    shown = page(window, ws.Screen)
    assert "Current window" in shown.summary.text() and "code.exe" in rows(shown.looks)[0]
    assert "language server" in rows(shown.kept)[0] and "5" in rows(shown.used)[0]
    shown.hold.click()
    assert screen.paused and "Paused" in shown.summary.text() and shown.hold.text() == "Resume"
    shown.hold.click()
    assert not screen.paused
    shown.forget.click()
    assert not screen.history
    shown.kept.setCurrentRow(0)
    shown.drop.click()
    shown.drop.click()
    assert screen_notes.notes() == []


def test_the_overview_shows_goals_projects_and_owns_the_data_controls(window, tmp_path, monkeypatch):
    from core import data_control, goals, planner
    goals.add("ship the app", milestones=["design"])
    planner.add_task("call the bank")
    overview = page(window, ws.Overview)
    assert "1 open" in overview.figures.toPlainText() and "call the bank" not in overview.profile.toPlainText()
    assert any("ship the app (0 of 1" in row for row in rows(overview.goals))
    overview.goals.setCurrentRow(0)
    overview.done.click()
    assert "(1 of 1" in rows(overview.goals)[0]
    overview.goal.setText("learn Rust")
    overview.steps.setText("book; project")
    overview.add.click()
    assert any("learn Rust (0 of 2" in row for row in rows(overview.goals))
    overview.review.click()
    assert "No projects are listed yet" in overview.projects.toPlainText()
    deleted = []
    monkeypatch.setattr(data_control, "delete_all", lambda: deleted.append(1) or "Removed.")
    overview.delete.click()
    assert not deleted and "again" in overview.status.text()
    overview.delete.click()
    assert deleted == [1]
