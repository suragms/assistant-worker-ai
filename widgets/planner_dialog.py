"""Tasks, reminders and notes: view, add, edit and remove."""
from __future__ import annotations

import threading
from datetime import datetime

from PyQt6.QtCore import QDateTime, Qt, pyqtSignal
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDateTimeEdit, QDialog, QLineEdit, QScrollArea,
                             QVBoxLayout, QWidget)

from core import planner
from theme import C
from widgets.ui_kit import Dropdown, card, label, push, row, sheet

REPEATS = [("Once", "none"), ("Every day", "daily"), ("Every weekday", "weekdays"),
           ("Every week", "weekly"), ("Every month", "monthly")]


def _extra_sheet() -> str:
    return f"""
        QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {C.TEXT_DIM};
            border-radius: 5px; background: {C.PANEL2}; }}
        QCheckBox::indicator:checked {{ background: {C.PRI}; border-color: {C.PRI}; }}
        QCheckBox::indicator:focus {{ border: 2px solid {C.PRI}; }}
        QDateTimeEdit {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER_B};
            border-radius: 8px; padding: 0 10px; min-height: 34px; font: 10pt "Segoe UI"; }}
        QDateTimeEdit:focus {{ border: 2px solid {C.PRI}; padding: 0 9px; }}
        QDateTimeEdit::up-button, QDateTimeEdit::down-button {{ width: 0; }}
    """


class PlannerDialog(QDialog):
    _changed = pyqtSignal()        # the store may change on any thread
    _finished = pyqtSignal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Planner")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(sheet() + _extra_sheet())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 12)
        outer.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page = QWidget()
        page.setObjectName("page")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 4)
        layout.setSpacing(12)
        scroll.setWidget(page)
        outer.addWidget(scroll)
        layout.addWidget(label("Planner", "title"))
        layout.addWidget(label("Stored on this PC. You can also ask: \u201cadd milk to my list\u201d or "
                               "\u201cwhat's my day?\u201d", "hint"))

        frame, box = card("Tasks")
        self.new_task = self._adder(box, "Add a task", lambda text: planner.add_task(text))
        self.tasks = self._list(box)
        self.show_done = QCheckBox("Show finished tasks")
        self.show_done.setStyleSheet(f"color: {C.TEXT_DIM};")
        self.show_done.toggled.connect(lambda _on: self.refresh())
        box.addWidget(self.show_done)
        layout.addWidget(frame)

        frame, box = card("Reminders", "They appear even when the assistant is closed.")
        self.message = QLineEdit()
        self.message.setPlaceholderText("Remind me to…")
        self.message.setAccessibleName("Reminder text")
        box.addWidget(self.message)
        self.when = QDateTimeEdit(self._next_hour())
        self.when.setDisplayFormat("ddd d MMM yyyy, HH:mm")
        self.when.setCalendarPopup(False)
        self.when.setAccessibleName("Reminder date and time")
        self.repeat = Dropdown()
        self.repeat.setAccessibleName("Repeat")
        for text, value in REPEATS:
            self.repeat.addItem(text, value)
        self.set_button = push("Set reminder", self.set_reminder, "primary")
        controls = row(self.when, self.repeat, self.set_button)
        controls.setStretch(0, 1)
        box.addLayout(controls)
        self.reminders = self._list(box)
        layout.addWidget(frame)

        frame, box = card("Notes")
        self.new_note = self._adder(box, "Add a note", lambda text: planner.add_note(text))
        self.notes = self._list(box)
        layout.addWidget(frame)
        layout.addStretch()

        self.status = label("", "hint")
        self.undo = push("Undo", self._undo)
        self.undo.hide()
        self._removed = None
        footer = row(self.status, self.undo, push("Close", self.close))
        footer.setStretch(0, 1)
        footer.setContentsMargins(24, 0, 24, 0)
        outer.addLayout(footer)

        # Queued, so a list is never rebuilt inside the signal of one of its own rows.
        self._changed.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        self._finished.connect(self._reminder_done)
        self._notify = self._changed.emit
        planner.subscribe(self._notify)
        self.refresh()
        available = self.screen().availableGeometry().height() if self.screen() else 768
        self.resize(600, min(780, available - 80))

    def done(self, result):
        planner.unsubscribe(self._notify)
        super().done(result)

    def closeEvent(self, event):
        planner.unsubscribe(self._notify)
        super().closeEvent(event)

    @staticmethod
    def _next_hour():
        now = QDateTime.currentDateTime()
        return now.addSecs(3600 - (now.time().minute() * 60 + now.time().second()))

    @staticmethod
    def _list(box):
        holder = QVBoxLayout()
        holder.setSpacing(6)
        box.addLayout(holder)
        return holder

    def _adder(self, box, text, add):
        editor = QLineEdit()
        editor.setPlaceholderText(text + "\u2026")
        editor.setAccessibleName(text)

        def submit():
            if editor.text().strip() and self._try(lambda: add(editor.text())):
                editor.clear()
        editor.returnPressed.connect(submit)
        layout = row(editor, push("Add", submit))
        layout.setStretch(0, 1)
        box.addLayout(layout)
        return editor

    def _say(self, text, removed=None):
        self._removed = removed
        self.status.setText(text)
        self.undo.setVisible(removed is not None)

    def _try(self, work) -> bool:
        try:
            work()
        except planner.PlannerError as exc:
            self._say(str(exc))
            return False
        self._say("")
        return True

    # ── Lists ────────────────────────────────────────────────────────────────

    def refresh(self):
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit) and focused.property("row") and focused.isModified() \
                and self.isAncestorOf(focused):
            return  # keep what is being typed; finishing the edit refreshes
        try:
            tasks = planner.open_tasks()
            if self.show_done.isChecked():
                tasks += [t for t in planner.items("tasks") if t.get("done")]
            reminders, notes = planner.upcoming(), planner.items("notes")
        except planner.PlannerError as exc:
            self._say(str(exc))
            return
        self._fill(self.tasks, [self._task_row(task) for task in tasks], "No open tasks.")
        self._fill(self.reminders, [self._reminder_row(*pair) for pair in reminders], "No reminders are set.")
        self._fill(self.notes, [self._item_row("notes", note) for note in reversed(notes)], "No notes yet.")

    @staticmethod
    def _fill(layout, rows, empty):
        while layout.count():
            old = layout.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for widget in rows or [label(empty, "hint")]:
            layout.addWidget(widget)

    def _item_row(self, kind, item, first=None, note=""):
        holder = QWidget()
        editor = QLineEdit(item["text"])
        editor.setCursorPosition(0)
        editor.setProperty("row", True)
        editor.setAccessibleName(f"{kind[:-1].capitalize()}: {item['text']}")

        def finish():
            text = editor.text().strip()
            if not editor.isModified():
                return
            editor.setModified(False)
            if text and text != item["text"]:
                self._try(lambda: planner.update(kind, item["id"], text=text))
            self._changed.emit()
        editor.editingFinished.connect(finish)
        remove = push("Delete", lambda: self._delete(kind, item))
        remove.setAccessibleName(f"Delete {item['text']}")
        parts = [w for w in (first, editor, label(note, "hint") if note else None, remove) if w]
        for part in parts:
            if part.property("role") == "hint":
                part.setWordWrap(False)
        layout = row(*parts)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setStretch(parts.index(editor), 1)
        holder.setLayout(layout)
        return holder

    def _task_row(self, task):
        from actions.planner import set_done
        box = QCheckBox()
        box.setChecked(bool(task.get("done")))
        box.setAccessibleName(f"Done: {task['text']}")
        box.toggled.connect(lambda on: self._try(lambda: set_done(task["id"], on)))
        return self._item_row("tasks", task, box, f"Due {task['due']}" if task.get("due") else "")

    def _reminder_row(self, when, item):
        holder = QWidget()
        repeat = item.get("repeat", "none")
        timing = planner.say_when(when) if repeat == "none" else planner.say_repeat(
            datetime.fromisoformat(item["when"]), repeat)
        text = label(f"{item['message']}\n{timing[0].upper()}{timing[1:]}")
        text.setWordWrap(True)
        cancel = push("Cancel", lambda: self._cancel(item, cancel))
        cancel.setAccessibleName(f"Cancel reminder {item['message']}")
        layout = row(text, cancel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setStretch(0, 1)
        holder.setLayout(layout)
        return holder

    def _delete(self, kind, item):
        from actions.planner import delete_item
        if self._try(lambda: delete_item(kind, item["id"])):
            self._say(f"Deleted '{item['text'][:60]}'.", (kind, item))

    def _undo(self):
        if self._removed:
            removed = self._removed
            self._try(lambda: planner.restore(*removed))

    # ── Reminders use the system scheduler, so they run off the window's thread ──

    def _in_background(self, work):
        def run():
            try:
                reply = work()
            except Exception as exc:
                reply = f"That did not work: {exc}"
            try:
                self._finished.emit(reply, reply.startswith("Reminder set"))
            except RuntimeError:
                pass  # the window was closed meanwhile
        threading.Thread(target=run, daemon=True, name="planner-reminder").start()

    def set_reminder(self):
        text = self.message.text().strip()
        if not text:
            self._say("Type what the reminder should say.")
            self.message.setFocus()
            return
        from actions.reminder import create
        when = self.when.dateTime().toPyDateTime().replace(second=0, microsecond=0)
        repeat = self.repeat.currentData()
        self.set_button.setEnabled(False)
        self._say("Setting the reminder\u2026")
        self._in_background(lambda: create(text, when, repeat))

    def _reminder_done(self, reply, created):
        self.set_button.setEnabled(True)
        self._say(reply)
        if created:
            self.message.clear()
        self.refresh()

    def _cancel(self, item, button):
        from actions.reminder import cancel
        button.setEnabled(False)
        self._in_background(lambda: cancel(item))


def open_planner(window) -> PlannerDialog:
    """One planner per window; asking again brings it forward."""
    dialog = getattr(window, "_planner_dialog", None)
    if dialog is None:
        dialog = window._planner_dialog = PlannerDialog(window)
        dialog.finished.connect(lambda _code: setattr(window, "_planner_dialog", None))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog
