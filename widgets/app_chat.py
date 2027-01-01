"""Controls above the conversation, and a preview of the file that was attached."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QVBoxLayout, QWidget

from core.knowledge import conversations
from theme import C
from widgets import markdown_style
from widgets.conversation_log import ASSISTANT, NOTE, YOU
from widgets.icons import IconButton
from widgets.ui_kit import Dialog, label

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}


class ChatToolbar(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_ = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 6, 16, 0)
        layout.setSpacing(2)
        layout.addStretch()
        self.copy = IconButton("copy", "Copy the last answer", self.copy_answer, size=32)
        self.code = IconButton("code", "Copy the code in the last answer", self.copy_code, size=32)
        self.again = IconButton("refresh", "Answer the last request again", self.regenerate, size=32)
        self.stop = IconButton("stop", "Stop answering", window._agent_controls.stop, size=32)
        self.past = IconButton("history", "Past conversations", self.history, size=32)
        self.clear = IconButton("trash", "Clear this conversation", self.clear_view, size=32)
        for button in (self.copy, self.code, self.again, self.stop, self.past, self.clear):
            button.quiet = True
            layout.addWidget(button)

    def copy_answer(self) -> None:
        if text := self.window_._log.last(ASSISTANT):
            QApplication.clipboard().setText(text)
            self.window_._log.add(NOTE, "The answer is on the clipboard.")

    def copy_code(self) -> None:
        if blocks := markdown_style.code_blocks(self.window_._log.last(ASSISTANT)):
            QApplication.clipboard().setText("\n\n".join(blocks))
            self.window_._log.add(NOTE, "The code is on the clipboard.")
        else:
            self.window_._log.add(NOTE, "The last answer has no code.")

    def regenerate(self) -> None:
        if text := self.window_._log.last(YOU):
            self.window_._ask(text)

    def clear_view(self) -> None:
        self.window_._log.clear_conversation()

    def history(self) -> None:
        dialog = Dialog(self.window_)
        dialog.setWindowTitle("Past conversations")
        layout = QVBoxLayout(dialog)
        hint = label("Short notes on earlier conversations. The words themselves are not kept.", "hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        listing = QListWidget()
        listing.setAccessibleName("Past conversations")
        listing.setWordWrap(True)
        for note in conversations.all_notes():
            listing.addItem(f"{note['date']} {note['time']}  {note['summary']}")
        if not listing.count():
            listing.addItem("There are no notes yet.")
        layout.addWidget(listing)
        dialog.resize(520, 420)
        dialog.open()
        self.dialog = dialog


class AttachmentCard(QFrame):
    """What was attached: a picture of it when it is a picture, otherwise its name."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"QFrame {{ background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 12px; }}"
                           "QLabel { border: none; background: transparent; }")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 8, 8)
        self.picture = QLabel()
        self.name = QLabel()
        self.name.setStyleSheet(f"color: {C.TEXT};")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.name.setProperty("i18n_verbatim", True)
        close = IconButton("close", "Hide the preview", self.hide, size=26)
        close.quiet = True
        layout.addWidget(self.picture)
        layout.addWidget(self.name, 1)
        layout.addWidget(close)
        self.hide()

    def show_file(self, path: str) -> None:
        picture = QPixmap(path) if Path(path).suffix.lower() in IMAGES else QPixmap()
        self.picture.setVisible(not picture.isNull())
        if not picture.isNull():
            self.picture.setPixmap(picture.scaled(96, 64, Qt.AspectRatioMode.KeepAspectRatio,
                                                  Qt.TransformationMode.SmoothTransformation))
        self.name.setText(Path(path).name)
        self.show()
