"""The first start: a name, a key, or the way to go on without one."""
from __future__ import annotations

from PyQt6.QtCore import QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QHBoxLayout, QLineEdit

from widgets.sheet import Sheet
from widgets.ui_kit import field, label, push, sealed

_KEY_PAGE = "https://aistudio.google.com/apikey"


class SetupSheet(Sheet):
    """Also shown when Gemini did not accept the key; then it asks for nothing else."""

    done = pyqtSignal(str, str)  # key, name of the user
    offline = pyqtSignal(str)    # name of the user
    other = pyqtSignal(str)      # name of the user, who wants to pick another AI

    def __init__(self, parent, name="", rejected=False):
        super().__init__(
            parent, "Gemini did not accept the key" if rejected else "Set up your assistant",
            "Paste it again, or create a new one." if rejected else
            "With a Gemini key you can talk with it in real time. Without one it works offline with simple "
            "commands, or through OpenAI, Claude or Ollama.", width=460, closable=False)
        self.body.addSpacing(6)
        self.called = QLineEdit(name)
        self.called.setPlaceholderText("Your name (optional)")
        if not rejected:
            field(self.body, "What should it call you?", self.called)
            self.body.addSpacing(8)
        self.key = QLineEdit()
        self.key.setPlaceholderText("Paste your key")
        self.key.setAccessibleName("Gemini API key")
        self.key.textEdited.connect(lambda _text: self.show_problem(""))
        self.body.addWidget(label("Gemini API key"))
        self.body.addLayout(sealed(self.key))
        self.problem = label("", "error")
        self.problem.hide()
        self.body.addWidget(self.problem)
        self.body.addWidget(label("It is saved on this PC and sent only to Google.", "hint"))
        create = QHBoxLayout()
        create.addWidget(push("Create a key for free", lambda: QDesktopServices.openUrl(QUrl(_KEY_PAGE))))
        create.addStretch()
        self.body.addLayout(create)
        self.primary = push("Start", self._start, "primary")
        self.footer.addWidget(push("Use offline", lambda: self.offline.emit(self._name())))
        self.footer.addWidget(push("Use another AI", lambda: self.other.emit(self._name())))
        self.footer.addStretch()
        self.footer.addWidget(self.primary)
        self.first = self.key if rejected or name else self.called

    def _name(self):
        return self.called.text().strip()

    def _start(self):
        key = self.key.text().strip()
        if key:
            self.done.emit(key, self._name())
        else:
            self.show_problem("Paste a key first, or choose one of the ways without it.")
            self.key.setFocus()

    def show_problem(self, text):
        self.problem.setText(text)
        self.problem.setVisible(bool(text))
