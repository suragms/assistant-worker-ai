"""The message box: type, talk, share the screen and send, in one place."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from theme import C, TEXT_FONT
from widgets.conversation_log import column_side
from widgets.icons import IconButton
from widgets.ui_kit import ink_on

_MOST_LINES = 7
_PAD = 16  # from the edge of the card to the words, which line up with the conversation


def dropped_file(data) -> str:
    """Path of the first real file in dragged or pasted data, or ""."""
    for url in data.urls() if data.hasUrls() else ():
        if url.isLocalFile() and Path(url.toLocalFile()).is_file():
            return url.toLocalFile()
    return ""


class MessageEdit(QPlainTextEdit):
    """Grows with its words. Enter sends, Shift+Enter starts a new line."""

    returnPressed = pyqtSignal()
    file_given = pyqtSignal(str)  # a file was dropped or pasted here

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(QFont(TEXT_FONT, 11))
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.setStyleSheet(f"""
            QPlainTextEdit {{ color: {C.TEXT}; background: transparent; border: none;
                selection-background-color: {C.PRI}; selection-color: {ink_on(C.PRI)}; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; }}
            QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 4px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        """)
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self._fit())
        self._fit()

    def _fit(self):
        """This document counts its height in lines, wrapped ones included."""
        lines = max(1, min(_MOST_LINES, round(self.document().size().height())))
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if self.document().size().height() > _MOST_LINES
                                        else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(lines * QFontMetrics(self.font()).lineSpacing() + 4)

    # The rest of the app talks to it as if it were a line of text.

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        self.setPlainText(text)
        self.moveCursor(self.textCursor().MoveOperation.End)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.returnPressed.emit()
        else:
            super().keyPressEvent(event)

    def canInsertFromMimeData(self, source):
        return bool(dropped_file(source)) or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        path = dropped_file(source)
        if path:
            self.file_given.emit(path)
        else:
            super().insertFromMimeData(source)


class Composer(QWidget):
    """A card with the words on top and the controls below them."""

    sent = pyqtSignal()

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self._name, self._inviting = name, False
        self.edit = MessageEdit()
        self.edit.setAccessibleName(f"Message {name}")
        self.edit.returnPressed.connect(self._send)
        self.edit.textChanged.connect(self._changed)
        self.send = IconButton("send", "Send", self._send, kind="primary")
        self._left, self._right = QHBoxLayout(), QHBoxLayout()
        for part in (self._left, self._right):
            part.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addLayout(self._left)
        row.addStretch()
        row.addLayout(self._right)
        row.addWidget(self.send)
        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(8)
        words = QHBoxLayout()
        words.setContentsMargins(0, 0, 8, 0)
        words.addWidget(self.edit)
        self._layout.addLayout(words)
        self._layout.addLayout(row)
        self.setFocusProxy(self.edit)
        self.invite(False)
        self._changed()

    def add(self, control, at_end=False):
        (self._right if at_end else self._left).addWidget(control)

    def invite(self, file_is_over):
        """While a file is dragged over the window, say what letting go does."""
        self._inviting = file_is_over
        self.edit.setPlaceholderText("Drop the file to open it" if file_is_over else f"Message {self._name}")
        self.update()

    def rename(self, name):
        self._name = name
        self.edit.setAccessibleName(f"Message {name}")
        self.invite(self._inviting)

    def _changed(self):
        self.send.setEnabled(bool(self.edit.text().strip()))

    def _send(self):
        if self.edit.text().strip():
            self.sent.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        side = column_side(self.width())
        self._layout.setContentsMargins(side, 8 + 13, side - 8, 14 + 9)

    def paintEvent(self, _event):
        side = column_side(self.width()) - _PAD
        card = QRectF(self.rect()).adjusted(side + .5, 8.5, -side - .5, -14.5)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            colour = C.PRI if self._inviting else C.PRI_DIM if self.edit.hasFocus() else C.BORDER_B
            painter.setPen(QPen(QColor(colour), 1.6 if self._inviting else 1.2))
            painter.setBrush(QColor(C.PANEL))
            painter.drawRoundedRect(card, 22, 22)
        finally:
            painter.end()
