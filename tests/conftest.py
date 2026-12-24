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
