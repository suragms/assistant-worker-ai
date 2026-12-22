"""A small type-anywhere command line, opened with Ctrl+F9."""
from __future__ import annotations

import os
import threading

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QCursor, QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from core.hotkey import PushToTalk

CHORD = ("ctrl", "f9")


class CommandBar(QWidget):
    pressed = pyqtSignal()

    def __init__(self, window):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.window_ = window
        self._previous = None
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a command — Enter to run, Esc to close")
        self.input.setAccessibleName("Command bar")
        self.input.setMaxLength(2000)
        layout = QVBoxLayout(self)
        layout.addWidget(self.input)
        self.resize(520, 52)
        self.input.returnPressed.connect(self.submit)
        QShortcut(QKeySequence("Esc"), self).activated.connect(self.dismiss)
        self.pressed.connect(self.toggle)
        # The key is watched on its own thread; the signal hops to the Qt thread.
        self.hotkey = PushToTalk(lambda held: held and self.pressed.emit(), CHORD)
        if self.hotkey.start() != "global":
            QShortcut(QKeySequence("Ctrl+F9"), window).activated.connect(self.toggle)

    def toggle(self):
        if self.isVisible():
            self.dismiss()
            return
        if os.name == "nt":
            import ctypes
            self._previous = ctypes.windll.user32.GetForegroundWindow()
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + area.height() // 4)
        self.input.clear()
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def dismiss(self):
        self.hide()
        if self._previous:
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(self._previous)
            self._previous = None

    def submit(self):
        text = self.input.text().strip()
        self.dismiss()
        callback = getattr(self.window_, "on_text_command", None)
        if text and callback:
            self.window_._log.append_log(f"You: {text}")
            threading.Thread(target=callback, args=(text,), daemon=True).start()

    def shutdown(self):
        self.hotkey.stop()
        self.hide()
