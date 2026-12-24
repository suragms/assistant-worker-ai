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
