"""Questions that only the user's own hand can answer; the model has no part in them."""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal

from theme import C
from widgets.sheet import Sheet
from widgets.ui_kit import label, push, readable


class QuestionSheet(Sheet):
    """Before something that cannot be undone. The answer goes to core/confirm.py."""
    answered = pyqtSignal(bool)

    def __init__(self, parent, title, detail=""):
        title, detail = readable(title.strip()), readable(detail)
        super().__init__(parent, title if title.endswith(("?", ".", "!")) else f"{title}?", width=420,
                         closable=False, edge=C.ACC)
        if detail:
            words = label(detail)
            words.setWordWrap(True)
            self.body.addWidget(words)
        self.body.addWidget(label("Nothing happens until you allow it.", "hint"))
        self.allow = push("Allow", lambda: self.answered.emit(True), "primary")
        self.cancel = push("Cancel", self.leave)
        self.footer.addStretch()
        self.footer.addWidget(self.cancel)
        self.footer.addWidget(self.allow)
        self.first = self.cancel  # Enter without reading must never allow anything

    def leave(self):
        self.answered.emit(False)

    def mousePressEvent(self, event):
        event.accept()  # beside the card is no answer


class LiveSheet(Sheet):
    """Before live control is used for the first time, as this one button shares the screen by itself."""
    agreed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent, "Start live control?", width=440, edge=C.ACC)
        words = label("The assistant listens, and sees the window you are using, until you end live control.")
        words.setWordWrap(True)
        self.body.addWidget(words)
        self.body.addWidget(label(
            "What it sees goes to the AI provider you chose. With Gemini that includes about one picture a second. "
            "Password fields and the apps you excluded stay hidden, and risky actions still ask first.", "hint"))
        self.body.addWidget(label(
            "Stop it at any time with the Stop button, Esc twice while it is acting, or Ctrl+Alt+F10.", "hint"))
        self.first = push("Cancel", self.leave)
        self.footer.addStretch()
        self.footer.addWidget(self.first)
        self.footer.addWidget(push("Start live control", self.agreed.emit, "primary"))
