"""The conversation: what was said, and the words being said right now.

Each message is one text block. The user's words sit in a bubble on the right, painted
behind the text; the assistant's are plain text on the left. Words that are still being
spoken are dimmer and grow in place until the final line replaces them.
Diagnostics never enter the conversation; they are kept for the log window.
"""
from collections import deque

from PyQt6.QtCore import QEvent, QPoint, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextLayout, QTextOption
from PyQt6.QtWidgets import QTextEdit

from theme import C, TEXT_FONT

YOU, ASSISTANT, NOTE, PROBLEM = 1, 2, 3, 4
_LIVE = 16            # added to YOU or ASSISTANT while the words are still coming
_COLUMN = 720         # widest line of conversation
_PAD, _LIFT = 14, 9   # space between the words and the edge of their bubble
_BREAK = "\u2028"     # a line break inside a message


class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)
    said = pyqtSignal(int, str)  # who, final words

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.document().setMaximumBlockCount(600)
        self.document().setDocumentMargin(0)
        self.setFont(QFont(TEXT_FONT, 11))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(f"""
            QTextEdit {{ background: transparent; color: {C.TEXT}; border: none;
                selection-background-color: {C.PRI_DIM}; selection-color: {C.WHITE}; }}
            QScrollBar:vertical {{ background: transparent; width: 10px; }}
            QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 5px; min-height: 32px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        """)
        self._ai_name_lc = "assistant worker"
        self.diagnostics = deque(maxlen=300)
        self._sig.connect(self._enqueue)

    # ── Adding words ─────────────────────────────────────────────────────────

    def append_log(self, text):
        """Thread-safe: a finished line such as "You: hello"."""
        self._sig.emit(str(text))

    def add(self, who, text):
        """A finished message that was not spoken, such as a typed one."""
        self._keep_place(lambda: self._insert(who, text))
        self.said.emit(who, text)

    def set_live(self, who, text):
        """Words said so far. An empty text drops them."""
        block = self._live(who)
        if not text:
            if block is not None:
                self._keep_place(lambda: self._remove(block))
        elif block is not None:
            self._keep_place(lambda: self._write(block, text, who | _LIVE))
        else:
            self._keep_place(lambda: self._insert(who | _LIVE, text))

    def _enqueue(self, text):
        if text.startswith(("SYS:", "[")):
            self.diagnostics.append(text)
            return
        head, colon, rest = text.partition(":")
        who = {"you": YOU, self._ai_name_lc: ASSISTANT, "err": PROBLEM}.get(head.strip().lower()) if colon else None
        words = rest.strip() if who else text.strip()
        who = who or NOTE
        block = self._live(who)
        self._keep_place(lambda: self._insert(who, words) if block is None else self._write(block, words, who))
        self.said.emit(who, words)

    def messages(self):
        """(who, words, still being spoken) for each message, oldest first."""
        found = []
        for block in self._blocks():
            state = block.userState()
            who = state & ~_LIVE
            found.append((NOTE if who == PROBLEM else who, block.text().replace(_BREAK, "\n"), bool(state & _LIVE)))
        return found

    # ── Blocks ───────────────────────────────────────────────────────────────

    def _blocks(self):
        block = self.document().begin()
        while block.isValid():
            if block.userState() > 0:
                yield block
            block = block.next()

    def _live(self, who):
        block = self.document().lastBlock()
        for _ in range(8):  # live words are always near the end
            if not block.isValid():
                return None
            if block.userState() == who | _LIVE:
                return block
            block = block.previous()
        return None

    def _insert(self, state, text):
        """At the end, but what the user said stays above an answer that is still running."""
        cursor = QTextCursor(self.document())
        answer = self._live(ASSISTANT) if state & ~_LIVE == YOU else None
        if answer is not None and self._live(YOU) is None:
            cursor.setPosition(answer.position())
            cursor.insertBlock()
            below, above = cursor.block(), cursor.block().previous()
            self._style(below, ASSISTANT | _LIVE)
            self._write(above, text, state)
            return
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if cursor.block().userState() > 0:
            cursor.insertBlock()
        self._write(cursor.block(), text, state)

    def _write(self, block, text, state):
        text = text.replace("\r\n", "\n").replace("\n", _BREAK)
        old = block.text()
        cursor = QTextCursor(block)
        if text.startswith(old) and old:  # keeps a selection the user is making
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            cursor.insertText(text[len(old):])
        elif text != old:
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(text)
        self._style(block, state)

    def _remove(self, block):
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        block.setUserState(-1)
        if block.previous().isValid():
            state = block.previous().userState()
            cursor.deletePreviousChar()
            self.document().lastBlock().setUserState(state)

    # ── Looks ────────────────────────────────────────────────────────────────

    def _style(self, block, state):
        block.setUserState(state)
        who = state & ~_LIVE
        shape = QTextBlockFormat()
        shape.setLineHeight(128, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        first = not block.previous().isValid()
        gap = 26 if who == YOU else 16
        shape.setTopMargin(_LIFT + 4 if first else gap)
        shape.setBottomMargin(_LIFT)
        shape.setRightMargin(_PAD if who == YOU else 32)
        shape.setLeftMargin(self._indent(block.text()) if who == YOU else 0)
        cursor = QTextCursor(block)
        cursor.setBlockFormat(shape)
        words = QTextCharFormat()
        if state & _LIVE:
            words.setForeground(QColor(C.TEXT_DIM))
        elif who in (NOTE, PROBLEM):
            words.setForeground(QColor(C.RED if who == PROBLEM else C.TEXT_DIM))
            words.setFontPointSize(10)
        cursor.setBlockCharFormat(words)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(words)

    def _indent(self, text):
        """Left margin that makes a bubble just as wide as its words."""
        column = self.viewport().width()
        room = max(80.0, column * .8 - 2 * _PAD)
        layout = QTextLayout(text or " ", self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        widest = 0.0
        while (line := layout.createLine()).isValid():
            line.setLineWidth(room)
            widest = max(widest, line.naturalTextWidth())
        layout.endLayout()
        return max(_PAD, column - widest - _PAD - 2)

    def bubbles(self):
        """(rectangle in the viewport, still being spoken) for the user's messages in view."""
        found, bottom = [], self.viewport().height()
        shift = self.verticalScrollBar().value()
        block = self.cursorForPosition(QPoint(0, 0)).block()
        while block.isValid():
            layout = block.layout()
            place = layout.position()
            if place.y() - shift > bottom:
                break
            if block.userState() & ~_LIVE == YOU and layout.lineCount():
                area = QRectF()
                for index in range(layout.lineCount()):
                    area = area.united(layout.lineAt(index).naturalTextRect())
                area.translate(place.x(), place.y() - shift)
                found.append((area.adjusted(-_PAD, -_LIFT, _PAD, _LIFT), bool(block.userState() & _LIVE)))
            block = block.next()
        return found

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(C.PRI_GHO))
            for area, live in self.bubbles():
                painter.setOpacity(.6 if live else 1.0)
                painter.drawRoundedRect(area, 18, 18)
        finally:
            painter.end()
        super().paintEvent(event)

    def _restyle(self):
        for block in list(self._blocks()):
            self._style(block, block.userState())

    def resizeEvent(self, event):
        """Long lines are hard to read, so the column stays narrow and centred."""
        side = max(24, (self.width() - _COLUMN) // 2)
        margins = self.viewportMargins()
        if margins.left() != side:
            self.setViewportMargins(side, 0, max(0, side - 10), 0)  # 10: the scroll bar
        super().resizeEvent(event)
        self._keep_place(self._restyle)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and self.document().begin().isValid():
            self._restyle()  # the theme changed: colours sit in the text itself

    def _keep_place(self, change):
        """Follow new words only while the reader is at the end."""
        bar = self.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 24
        change()
        if at_end:
            bar.setValue(bar.maximum())
