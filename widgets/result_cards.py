"""Cards under the conversation: search results, news and document reviews, and a quiz.

The window keeps what they do; this is how they look.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QTextEdit, QVBoxLayout, QWidget

from theme import C, TEXT_FONT
from widgets.conversation_log import column_side
from widgets.icons import IconButton
from widgets.ui_kit import label, push, sheet

_TALLEST = 280  # of a text before it scrolls


class _Column(QWidget):
    """Keeps its card as wide as the conversation above it."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(sheet())
        self.card = QFrame()
        self.card.setObjectName("card")
        self._layout = QVBoxLayout(self)
        self._layout.addWidget(self.card)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        side = column_side(self.width()) - 16
        self._layout.setContentsMargins(side, 6, side, 6)


class Reading(QTextEdit):
    """Text to read and copy. As tall as its words, up to a limit."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFont(QFont(TEXT_FONT, 11))
        self.document().setDocumentMargin(0)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(f"""
            QTextEdit {{ background: transparent; color: {C.TEXT}; border: none;
                selection-background-color: {C.PRI_DIM}; selection-color: {C.WHITE}; }}
        """)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, size):
        self.setFixedHeight(max(24, min(_TALLEST, round(size.height()) + 2)))


def _card(close):
    """(widget, layout of the card, title, a quiet word beside the title)."""
    column = _Column()
    column.hide()
    layout = QVBoxLayout(column.card)
    layout.setContentsMargins(16, 10, 10, 14)
    layout.setSpacing(8)
    head = QHBoxLayout()
    title, aside = label("", "section"), label("", "hint")
    aside.setWordWrap(False)
    button = IconButton("close", "Close", close or column.hide, size=28)
    button.quiet = True
    head.addWidget(title, stretch=1)
    head.addWidget(aside)
    head.addWidget(button)
    layout.addLayout(head)
    return column, layout, title, aside


def build_content_card(window):
    column, layout, window._content_title_lbl, window._content_ts_lbl = _card(None)
    window._content_display = Reading()
    window._content_display.setAccessibleName("Result")
    layout.addWidget(window._content_display)
    return column


def build_quiz_card(window):
    column, layout, window._quiz_title_lbl, window._quiz_count_lbl = _card(window._hide_quiz)
    window._quiz_q_lbl = label("")
    window._quiz_q_lbl.setWordWrap(True)
    layout.addWidget(window._quiz_q_lbl)
    window._quiz_answers = QWidget()
    window._quiz_answers_lay = QVBoxLayout(window._quiz_answers)
    window._quiz_answers_lay.setContentsMargins(0, 0, 6, 0)
    window._quiz_answers_lay.setSpacing(6)
    layout.addWidget(window._quiz_answers)
    window._quiz_note_lbl = label("")
    window._quiz_note_lbl.setWordWrap(True)
    window._quiz_note_lbl.hide()
    layout.addWidget(window._quiz_note_lbl)
    window._quiz_next_btn = push("Next question", window._quiz_next, "primary")
    window._quiz_next_btn.hide()
    layout.addWidget(window._quiz_next_btn, alignment=Qt.AlignmentFlag.AlignRight)
    window._quiz = None
    return column
