"""Unit tests for ActionHighlight and AgentOverlay Qt widgets."""
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from widgets.action_highlight import ActionHighlight
from widgets.agent_overlay import AgentOverlay


def test_action_highlight_widget_properties_and_bounds():
    app = QApplication.instance() or QApplication([])
    highlight = ActionHighlight()

    assert highlight.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert highlight.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

    # Trigger highlight
    highlight.highlight((100, 100, 300, 200), color="#00E5FF", duration_ms=500)
    app.processEvents()

    assert highlight.isVisible()
    assert highlight.timer.isActive()

    # Clear highlight
    highlight.clear()
    app.processEvents()
    assert not highlight.isVisible()
    assert not highlight.timer.isActive()

    highlight.deleteLater()


def test_agent_overlay_status_context_and_controls():
    app = QApplication.instance() or QApplication([])
    overlay = AgentOverlay()
    overlay.show()

    assert overlay.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus

    # Status updates
    overlay.set_status("ACTING", "Clicking Submit Button")
    app.processEvents()
    assert overlay.status_chip.text() == "ACTING"
    assert overlay.action_label.text() == "Clicking Submit Button"

    # Context updates
    overlay.set_context("chrome.exe", "Google Search - Chromium")
    app.processEvents()
    assert overlay.context_chip.text() == "chrome.exe · Google Search - Chromium"

    # Step progress updates
    overlay.set_step(2, 5, "Submit form")
    app.processEvents()
    assert overlay.step_label.text() == "Step 2 of 5: Submit form"
    assert overlay.step_label.isVisible()

    # Paused state
    overlay.set_paused(True)
    app.processEvents()
    assert overlay.pause_btn.text() == "Resume"
    assert overlay.status_chip.text() == "PAUSED"

    overlay.set_paused(False)
    app.processEvents()
    assert overlay.pause_btn.text() == "Pause"

    # Callbacks
    paused = []
    resumed = []
    stopped = []
    taken_over = []
    confirmed = []

    overlay.set_callbacks(
        on_pause=lambda: paused.append(True),
        on_resume=lambda: resumed.append(True),
        on_stop=lambda: stopped.append(True),
        on_take_over=lambda: taken_over.append(True),
    )

    # Click pause
    overlay.pause_btn.click()
    app.processEvents()
    assert len(paused) == 1

    # Click resume
    overlay.pause_btn.click()
    app.processEvents()
    assert len(resumed) == 1

    # Click stop
    overlay.stop_btn.click()
    app.processEvents()
    assert len(stopped) == 1
    assert overlay.status_chip.text() == "CANCELLED"

    # Click takeover
    overlay.takeover_btn.click()
    app.processEvents()
    assert len(taken_over) == 1
    assert overlay.status_chip.text() == "TAKEN_OVER"

    # Confirmation test
    overlay.show_confirmation(True, on_confirm=lambda: confirmed.append(True))
    app.processEvents()
    assert overlay.confirm_btn.isVisible()
    assert overlay.status_chip.text() == "WAITING_CONFIRMATION"

    overlay.confirm_btn.click()
    app.processEvents()
    assert len(confirmed) == 1
    assert not overlay.confirm_btn.isVisible()

    overlay.deleteLater()
