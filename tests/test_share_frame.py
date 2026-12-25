"""The line around what the assistant can see."""
import os
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QWidget

from core.screen_context import ScreenContext, ScreenScope
from theme import C
from widgets import motion
from widgets.share_frame import SCREENS, ShareFrame

APP = 7  # the shared window's handle


@pytest.fixture
def frame(desktop):
    motion.set_reduced(True)
    desktop.rect = (100, 80, 500, 400)
    value = ShareFrame(desktop.window, QWidget())
    yield value
    value.follow(None)


def edges(frame):
    return [edge for edge in frame.edges() if edge.isVisible()]


def colour_at_the_top(frame):
    """The colour of the line in the middle of its upper side."""
    top = min(edges(frame), key=lambda edge: edge.y() * 10 + edge.height())
    picture = top.grab().toImage()
    ratio = picture.devicePixelRatio()
    column = [picture.pixelColor(picture.width() // 2, y) for y in range(round(8 * ratio))]
    return max(column, key=lambda colour: colour.alpha())


def test_line_surrounds_the_window_and_lets_every_click_through(frame, desktop):
    frame.follow(APP)
    around = edges(frame)
    assert len(around) == 4 and frame._watch.isActive()
    middle = QRect(120, 100, 360, 280)
    assert not any(edge.geometry().intersects(middle) for edge in around), "nothing lies over the app itself"
    whole = QRect()
    for edge in around:
        whole = whole.united(edge.geometry())
        flags = edge.windowFlags()
        assert flags & Qt.WindowType.WindowTransparentForInput and flags & Qt.WindowType.WindowDoesNotAcceptFocus
        assert edge.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert whole.contains(QRect(100, 80, 400, 320)) and whole.width() < 420 and whole.height() < 340
    frame.follow(None)
    assert not edges(frame) and not frame._watch.isActive(), "nothing runs while nothing is shared"


def test_line_stays_on_the_screen_around_a_maximised_window(frame, desktop):
    screen = QApplication.primaryScreen().geometry()
    desktop.rect = (-8, -8, screen.width() + 8, screen.height() + 8)
    frame.follow(APP)
    assert len(edges(frame)) == 4
    assert all(screen.contains(edge.geometry()) for edge in edges(frame))
    assert colour_at_the_top(frame).alpha() > 200


def test_line_waits_until_a_moving_window_has_stopped(frame, desktop):
    frame.follow(APP)
    before = [edge.geometry() for edge in edges(frame)]
    frame._look()
    assert [edge.geometry() for edge in edges(frame)] == before
    for step in range(3):
        desktop.rect = (110 + step, 80, 510 + step, 400)
        frame._look()
        assert not edges(frame), "it does not trail behind"
    frame._look()
    assert [edge.geometry() for edge in edges(frame)] == [spot.translated(12, 0) for spot in before]


def test_line_goes_with_the_window_in_use(frame, desktop):
    asked = []
    frame.moved_on.connect(lambda: asked.append(1))
    frame.follow(APP)
    desktop.front, desktop.owner = 8, os.getpid()  # typing a line to the assistant is no reason
    frame._look()
    assert len(edges(frame)) == 4 and not asked
    desktop.owner = os.getpid() + 1
    for _ in range(3):
        frame._look()
    assert not edges(frame) and asked == [1], "one new look is asked for, not one after the other"
    desktop.front = APP
    frame._look()
    frame._look()
    assert len(edges(frame)) == 4


def test_line_is_not_drawn_across_the_assistants_own_window(frame, desktop):
    own = desktop.window
    own.setGeometry(300, 200, 400, 300)
    own.show()
    own.activateWindow()
    QApplication.processEvents()
    assert QApplication.activeWindow() is own
    frame.follow(APP)
    assert not edges(frame)
    own.setGeometry(200, 150, 160, 120)  # inside the shared window, clear of the line
    frame._look()
    assert len(edges(frame)) == 4
    own.setGeometry(300, 200, 400, 300)
    frame._look()
    assert not edges(frame)
    own.hide()
    QApplication.processEvents()
    frame._look()
    assert len(edges(frame)) == 4


def test_line_is_cool_while_looking_and_warm_while_acting(frame):
    def near(one, other):
        return max(abs(one.red() - other.red()), abs(one.green() - other.green()), abs(one.blue() - other.blue())) < 40
    frame.follow(APP)
    assert near(colour_at_the_top(frame), QColor(C.PRI))
    frame.act(True)
    assert near(colour_at_the_top(frame), QColor(C.ACC))
    frame.act(False)
    assert near(colour_at_the_top(frame), QColor(C.PRI))


def test_whole_desktop_has_a_line_on_every_screen(frame):
    frame.follow(SCREENS)
    assert len(edges(frame)) == 4 * len(QApplication.screens())
    frame._look()
    assert len(edges(frame)) == 4 * len(QApplication.screens())


def test_line_runs_around_once_and_then_rests(frame, monkeypatch, wait_for):
    monkeypatch.setattr(motion, "_frame_gap", lambda: 0)
    motion.set_reduced(False)
    frame.follow(APP)
    assert len(edges(frame)) == 4 and frame._animation is not None
    assert wait_for(lambda: frame._animation is None)
    assert all(part.drawn == 1 for part in frame._frames)


# ── In the app ───────────────────────────────────────────────────────────────

def seen(**changes):
    return ScreenContext(active_process="winword.exe", active_window_title="Letter", window_handle=APP,
                         scope=ScreenScope.WINDOW.value, **changes)


@pytest.fixture
def controls(ui, desktop, monkeypatch):
    desktop.rect = (100, 80, 500, 400)
    value = ui._win._agent_controls
    value.looks = []  # each time it would look at the screen
    monkeypatch.setattr(value, "pool", SimpleNamespace(start=value.looks.append))
    value.runtime.screen.scope = ScreenScope.WINDOW
    value._scope_changed(ScreenScope.WINDOW.value)
    return value


def test_line_is_there_exactly_while_something_can_be_seen(controls, desktop):
    frame = controls.frame
    assert not edges(frame), "not before the assistant has looked"
    controls.receive_context(seen())
    assert len(edges(frame)) == 4 and controls.chip.text() == "Sees Word"
    controls.receive_context(seen(privacy_flags=["excluded_window"]))
    assert not edges(frame)
    controls.receive_context(seen())
    controls.receive_context("Access is denied.")
    assert not edges(frame)
    controls.receive_context(seen())
    before = len(controls.looks)
    desktop.front = 9
    frame._look()
    assert len(controls.looks) == before + 1, "the new window is looked at without waiting for the next round"
    controls._scope_changed(ScreenScope.DESKTOP.value)
    assert len(edges(frame)) == 4 * len(QApplication.screens())
    controls._scope_changed(ScreenScope.OFF.value)
    assert not edges(frame) and not frame._watch.isActive()


def test_line_warms_up_with_the_work_and_cools_down_in_a_pause(controls):
    controls.receive_context(seen())
    controls.receive({"state": "Acting", "action": "ClickElement", "reason": "Open the file"})
    assert controls.frame._warm
    controls.receive({"state": "pause"})
    assert not controls.frame._warm
    controls.receive({"state": "continue"})
    assert controls.frame._warm
    controls.receive({"state": "completed"})
    assert not controls.frame._warm


def test_starting_from_the_main_window_does_not_look_like_a_failure(controls):
    controls.receive_context(ScreenContext(scope=ScreenScope.WINDOW.value, privacy_flags=["assistant_foreground"]))
    assert controls.chip.text() == "Sees the next window you use"


def test_a_change_of_window_while_looking_is_no_failure_either(controls, wait_for):
    controls.receive_context(seen())
    before = len(controls.looks)
    controls.receive_context(ScreenContext(scope=ScreenScope.WINDOW.value, privacy_flags=["window_changed"]))
    assert controls.chip.text() == "Sees Word" and wait_for(lambda: len(controls.looks) > before, 1)


def test_line_can_be_turned_off(controls, stored):
    from widgets.privacy_dialog import PrivacyDialog
    controls.receive_context(seen())
    dialog = PrivacyDialog(controls, stored)
    assert dialog.frame.isChecked(), "it is on unless the user turns it off"
    dialog.frame.setChecked(False)
    dialog.apply()
    controls.receive_context(seen())
    assert not edges(controls.frame) and stored().value("share_frame", True, type=bool) is False
    dialog = PrivacyDialog(controls, stored)
    dialog.frame.setChecked(True)
    dialog.apply()
    controls.receive_context(seen())
    assert len(edges(controls.frame)) == 4
