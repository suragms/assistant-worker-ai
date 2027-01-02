"""The task center, privacy, about and setup screens."""
import pytest
from PyQt6.QtWidgets import QApplication

from core import jobs, update, version
from core.jobs import JobError
from widgets import workspace as ws


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager(tmp_path, monkeypatch):
    """Set before any window exists: one of its threads may be making the shared manager."""
    found = jobs.JobManager(tmp_path / "jobs.json")
    monkeypatch.setattr(jobs, "_manager", found)
    yield found
    found.shutdown(2)


@pytest.fixture
def window(manager, qapp):
    found = ws.Workspace()
    yield found
    found.close()


def page(window, name):
    found = next(p for p in window.pages if p.name == name)
    found.refresh()
    return found


def test_a_failed_task_can_be_retried_and_its_report_saved(manager, window, monkeypatch, tmp_path):
    monkeypatch.setattr("core.documents.export.folder", lambda: tmp_path)

    def work(job):
        raise JobError("The network was down.", "offline")

    job = manager.start("research", "Look into it", work)
    assert job.ended.wait(5)
    center = page(window, "Activity")
    center.list.setCurrentRow(0)
    assert center.again.isEnabled()
    center.save_report()
    assert "network was down" in next(tmp_path.glob("*.md")).read_text()
    center.try_again()
    assert len(manager.all()) == 2 and "Look into it" in center.past.item(0).text()


def test_the_about_page_checks_only_when_asked_and_installs_only_on_a_second_press(window, monkeypatch):
    calls = []
    found = update.Release("9.0.0", "Better things", "https://github.com/x", "s", "c")
    monkeypatch.setattr(update, "check", lambda: calls.append("check") or found)
    monkeypatch.setattr(update, "download", lambda release: calls.append("download") or "setup.exe")
    monkeypatch.setattr(update, "install", lambda path: calls.append(("install", path)))
    about = page(window, "About")
    assert version.PRODUCT in about.details.toPlainText() and version.VERSION in about.details.toPlainText()
    assert calls == [] and not about.install.isEnabled()
    about.look(wait=True)
    assert "9.0.0" in about.notes.toPlainText() and "Better things" in about.notes.toPlainText()
    about.put_on(wait=True)
    assert calls == ["check"]
    about.put_on(wait=True)
    assert calls == ["check", "download", ("install", "setup.exe")]


def test_the_about_page_says_why_a_check_failed(window, monkeypatch):
    def check():
        raise update.UpdateError("Could not ask GitHub for releases: offline")

    monkeypatch.setattr(update, "check", check)
    about = page(window, "About")
    about.look(wait=True)
    assert "offline" in about.status.text() and not about.install.isEnabled()


def test_the_privacy_page_says_what_is_on_and_keeps_the_schedule(window):
    from core import backups
    privacy = page(window, "Privacy")
    said = privacy.state.toPlainText()
    for word in ("Microphone", "Screen", "Camera", "Files", "Memory", "Connected services", "Diagnostics"):
        assert word in said
    assert "Nothing is sent" in said
    privacy.every.setCurrentText("week")
    assert backups.every() == "week"


def test_the_setup_guide_walks_through_every_step_and_any_can_be_skipped(qapp):
    from widgets.setup_guide import STEPS, SetupGuide
    guide = SetupGuide()
    seen = []
    while True:
        seen.append(guide.title.text())
        assert guide.text.toPlainText().strip()
        if not guide.forward():
            break
    assert len(seen) == len(STEPS) == 9
    from memory.config_manager import load_api_keys
    assert load_api_keys()["onboarded"] is True


def test_restoring_saves_what_is_there_now_first(window, monkeypatch):
    from core import backups, data_control
    done = []
    monkeypatch.setattr(backups, "make", lambda: done.append("backup"))
    monkeypatch.setattr(data_control, "read_backup", lambda path: {"goals": {}})
    monkeypatch.setattr(data_control, "restore", lambda data: done.append("restore") or "Restored.")
    privacy = page(window, "Privacy")
    privacy.chosen = "old.awbackup"
    privacy.bring_back()
    assert done == []  # the first press only asks
    privacy.bring_back()
    assert done == ["backup", "restore"]
