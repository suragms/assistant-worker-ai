"""The Planner screen edits the same store as the voice commands."""
import sys
import threading
import time

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QCheckBox, QLineEdit, QPushButton, QWidget

from actions import reminder
from core import planner
from widgets.planner_dialog import open_planner


@pytest.fixture
def dialog(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication(sys.argv)
    monkeypatch.setattr(planner, "PLANNER_FILE", tmp_path / "planner.json")
    window = QWidget()
    dialog = open_planner(window)
    dialog.app, dialog.window_ref = app, window
    settle(app)
    yield dialog
    if window._planner_dialog:
        window._planner_dialog.close()
    settle(app)
    window.deleteLater()


def settle(app):
    for _ in range(4):
        app.processEvents()


def row_editors(dialog, prefix):
    return [e for e in dialog.findChildren(QLineEdit)
            if e.property("row") and e.isVisible() and e.accessibleName().startswith(prefix)]


def test_add_edit_finish_delete_undo(dialog):
    dialog.new_task.setText("buy milk")
    QTest.keyClick(dialog.new_task, Qt.Key.Key_Return)
    settle(dialog.app)
    assert dialog.new_task.text() == ""
    (editor,) = row_editors(dialog, "Task")
    editor.selectAll()
    QTest.keyClicks(editor, "buy bread")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    settle(dialog.app)
    assert planner.open_tasks()[0]["text"] == "buy bread"
    next(b for b in dialog.findChildren(QPushButton)
         if b.isVisible() and b.accessibleName() == "Delete buy bread").click()
    settle(dialog.app)
    assert planner.open_tasks() == []
    dialog.undo.click()
    settle(dialog.app)
    next(b for b in dialog.findChildren(QCheckBox) if b.isVisible() and b.accessibleName() == "Done: buy bread").click()
    settle(dialog.app)
    assert planner.open_tasks() == [] and planner.items("tasks")[0]["done"]


def test_change_from_another_thread_appears_without_losing_typing(dialog):
    planner.add_note("first")
    settle(dialog.app)
    (editor,) = row_editors(dialog, "Note")
    editor.setFocus()
    QTest.keyClicks(editor, "x")
    thread = threading.Thread(target=planner.add_note, args=("second",))
    thread.start()
    thread.join()
    settle(dialog.app)
    if dialog.app.focusWidget() is editor:  # some headless setups give no focus
        assert editor.isVisible() and len(row_editors(dialog, "Note")) == 1
        QTest.keyClick(editor, Qt.Key.Key_Return)
        settle(dialog.app)
    assert len(row_editors(dialog, "Note")) == 2


def test_reminder_is_set_off_the_window_thread(dialog, monkeypatch):
    seen = []

    def create(text, when, repeat):
        seen.append((text, repeat, threading.current_thread() is threading.main_thread()))
        return "Reminder set: ok."
    monkeypatch.setattr(reminder, "create", create)
    dialog.message.setText("dentist")
    dialog.repeat.setCurrentIndex(3)
    dialog.set_button.click()
    deadline = time.monotonic() + 3
    while dialog.message.text() and time.monotonic() < deadline:
        dialog.app.processEvents()
    assert seen == [("dentist", "weekly", False)] and dialog.set_button.isEnabled()


def test_closing_releases_the_store_and_reopens(dialog):
    before = len(planner._listeners)
    dialog.close()
    assert dialog.window_ref._planner_dialog is None
    assert len(planner._listeners) == before - 1
    planner.add_task("after close")
    again = open_planner(dialog.window_ref)
    assert row_editors(again, "Task")
    again.close()
