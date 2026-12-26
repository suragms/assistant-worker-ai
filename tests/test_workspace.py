"""The workspace window over the real stores: it shows what is there and its buttons do what they say."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication

from core import jobs, notifications
from core.knowledge import conversations, projects
from core.research import history
from core.workflows import store
from widgets import workspace as ws

app = QApplication.instance() or QApplication([])


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr("memory.config_manager.CONFIG_FILE", tmp_path / "api_keys.json")  # never the user's
    monkeypatch.setattr(jobs, "_manager", jobs.JobManager(), raising=False)
    made = ws.Workspace()
    made.show()
    yield made
    made.close()


def page(window, kind):
    found = next(p for p in window.pages if isinstance(p, kind))
    window.nav.setCurrentRow(window.pages.index(found))
    return found


def rows(listing):
    return [listing.item(i).text() for i in range(listing.count())]


def test_every_area_opens_with_nothing_saved(window):
    for number in range(window.nav.count()):
        window.nav.setCurrentRow(number)
        app.processEvents()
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
