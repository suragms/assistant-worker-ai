"""The question before something that cannot be undone.

The answer goes from the user's hand to core/confirm.py; the model has no part in it.
"""
from __future__ import annotations

from PyQt6.QtCore import pyqtSignal

from theme import C
from widgets.sheet import Sheet
from widgets.ui_kit import label, push


class QuestionSheet(Sheet):
    answered = pyqtSignal(bool)

    def __init__(self, parent, title, detail=""):
        title = title.strip()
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
