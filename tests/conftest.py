import os
import sys

import pytest


@pytest.fixture(autouse=True, scope="session")
def application():
    """One QApplication for the whole run, as in the app itself.

    A test that lets the first one go takes every animation after it along: Qt never
    starts its animation clock a second time.
    """
    if sys.platform.startswith("linux") and not (
            os.environ.get("QT_QPA_PLATFORM") or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        yield None  # nowhere to draw; the tests without windows still run
        return
    from PyQt6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication(sys.argv[:1])


@pytest.fixture(autouse=True)
def own_stores(tmp_path, monkeypatch):
    """Projects, notes, research and the like go to a folder of the test's own, never the user's."""
    import importlib
    for module, names in OWN_STORES.items():
        try:
            loaded = importlib.import_module(module)
        except ImportError:
            continue
        for name, file in names.items():
            monkeypatch.setattr(loaded, name, tmp_path / "stores" / file, raising=False)
    from core.knowledge import session
    session.clear()
    _no_real_accounts(monkeypatch)
    _no_web_search(monkeypatch)


@pytest.fixture(autouse=True)
def _back_to_english():
    """The interface language is held by the module, so one test's choice would reach the next."""
    yield
    from core import i18n
    if i18n.language() != "en":
        i18n.set_language("en", save=False)


def _no_web_search(monkeypatch):
    """The search library has its own network code, so it is stopped here by name."""
    try:
        import ddgs
    except ImportError:
        return

    def refused(*args, **kwargs):
        raise OSError("a test tried to search the web")

    for name in ("text", "news"):
        monkeypatch.setattr(ddgs.DDGS, name, refused, raising=False)


def _no_real_accounts(monkeypatch):
    """A test must never reach a real service: a proxy could add real credentials on the way."""
    from urllib.parse import urlsplit

    import requests

    from core.integrations import manager
    hosts = {host for account in manager.accounts().values() for host in account.hosts}
    hosts |= {"oauth2.googleapis.com", "login.microsoftonline.com", "github.com"}
    real = requests.request

    def guarded(method, url, *args, **kwargs):
        if urlsplit(str(url)).hostname in hosts:
            raise AssertionError(f"A test tried to reach {urlsplit(str(url)).hostname} without a stand-in.")
        return real(method, url, *args, **kwargs)

    monkeypatch.setattr(requests, "request", guarded)


OWN_STORES = {
    "core.i18n": {"SETTINGS": "language.json"},
    "core.decisions": {"FILE": "decisions.json"},
    "core.feedback": {"FILE": "feedback.json"},
    "core.goals": {"FILE": "goals.json"},
    "core.providers.usage": {"FILE": "usage.json"},
    "core.observe": {"FILE": "observations.json"},
    "core.improve": {"FILE": "workflow_versions.json"},
    "core.health": {"FILE": "health.json"},
    "core.knowledge.screen_notes": {"FILE": "screen_notes.json"},
    "core.knowledge.projects": {"PROJECTS_FILE": "projects.json"},
    "core.knowledge.conversations": {"FILE": "conversations.json"},
    "core.knowledge.habits": {"FILE": "habits.json"},
    "core.knowledge.semantic": {"CACHE_FILE": "embeddings.json"},
    "core.documents.library": {"FILE": "documents.json"},
    "core.research.history": {"FILE": "research.json"},
    "core.workflows.store": {"FILE": "workflows.json", "RUNS_FILE": "workflow_runs.json"},
    "core.notifications": {"FILE": "notifications.json"},
    "core.calendar": {"FILE": "calendar.json"},
    "core.planner": {"PLANNER_FILE": "planner.json"},
    "core.integrations.vault": {"FILE": "connections.json"},
    "core.integrations.audit": {"FILE": "service_log.json"},
    "core.agents.checkpoint": {"FILE": "unfinished_runs.json"},
}


@pytest.fixture(autouse=True)
def nothing_left(application):
    """What a test asked to be deleted is gone before the next one counts anything."""
    yield
    if application is not None:
        from PyQt6.QtCore import QEvent
        application.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def app():
    """The application with motion on, as a user has it."""
    from PyQt6.QtWidgets import QApplication
    from widgets import motion
    before = motion.reduced()
    motion.set_reduced(False)
    yield QApplication.instance() or QApplication([])
    motion.set_reduced(before)


@pytest.fixture
def wait_for(app):
    """wait_for(condition, seconds): the windows work on until the condition holds."""
    import time

    def wait(condition, seconds=3.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if condition():
                return True
            time.sleep(.005)
        return False
    return wait


@pytest.fixture
def stored(tmp_path):
    """Preferences in a file of their own, never the user's."""
    from PyQt6.QtCore import QSettings
    return lambda *_: QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def ui(app, stored, monkeypatch):
    """The whole main window, set up and without animations."""
    from core.paths import FACE_MODEL_PATH
    from ui import AssistantWorkerUI, AssistantWorkerWindow
    from widgets import motion
    monkeypatch.setattr("widgets.agent_controls.QSettings", stored)
    monkeypatch.setattr(AssistantWorkerWindow, "_check_config", lambda self: True)
    shown = AssistantWorkerUI(str(FACE_MODEL_PATH))
    motion.set_reduced(True)
    yield shown
    shown._win._agent_controls.shutdown()
    shown._win._tray.hide()
    shown._win._is_quitting = True
    shown._win.close()
    shown._win.deleteLater()


@pytest.fixture
def window(ui, app):
    ui._win.show_page("assistant")  # most of these tests are about the conversation
    ui._win.show()
    app.processEvents()
    return ui._win


@pytest.fixture
def desktop(app, monkeypatch):
    """One unscaled monitor and one window, as Windows would describe them."""
    from types import SimpleNamespace
    from PyQt6.QtWidgets import QWidget
    area = app.primaryScreen().geometry()
    ratio = app.primaryScreen().devicePixelRatio()
    state = SimpleNamespace(app=app, rect=(0, 0, 500, 500), front=7, owner=1)
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(
        MonitorFromRect=lambda rect: 1, GetMonitorInfo=lambda handle: {
            "Monitor": (area.left(), area.top(), area.left() + int(area.width() * ratio),
                        area.top() + int(area.height() * ratio)), "Device": "d"}))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        IsWindow=lambda h: True, IsIconic=lambda h: False, GetForegroundWindow=lambda: state.front,
        GetWindowRect=lambda h: state.rect))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda h: (0, state.owner)))
    state.window = QWidget()
    yield state
    state.window.deleteLater()
