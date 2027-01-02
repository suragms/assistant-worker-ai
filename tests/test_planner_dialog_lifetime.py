"""A planner dialog that goes away without being closed must not be called again."""
import pytest

from core import planner


def test_a_deleted_dialog_stops_listening(app):
    if app is None:
        pytest.skip("no display")
    from PyQt6 import sip
    from PyQt6.QtWidgets import QWidget

    from widgets.planner_dialog import PlannerDialog

    before = len(planner._listeners)
    window = QWidget()
    PlannerDialog(window)
    assert len(planner._listeners) == before + 1
    sip.delete(window)
    assert len(planner._listeners) == before
    planner.add_task("after the window is gone")
