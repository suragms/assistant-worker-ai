"""What to do with a text that was just copied. It leaves by itself."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from widgets.conversation_log import column_side
from widgets.icons import IconButton, PillButton
from widgets.ui_kit import label, paint_card, sheet

_STAYS = 8000
_WAYS = (("Translate", "Translate this text to English: "), ("Summarise", "Summarise this: "),
         ("Explain", "Explain this: "), ("Correct", "Fix grammar and spelling: "))
_SECRET = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")


def is_secret(data) -> bool:
    """Password managers mark what they copy, so that nothing shows or keeps it."""
    return any(mark in name for name in data.formats() for mark in _SECRET)


class ClipboardCard(QWidget):
    chosen = pyqtSignal(str)  # the whole request

    def __init__(self, stage):
        super().__init__(stage)
        self.hide()
        self.setStyleSheet(sheet())
        self._text = ""
        self.preview = label("", "hint")
        self.preview.setWordWrap(False)
        close = IconButton("close", "Close", self.hide, size=26)
        close.quiet = True
        head, ways = QHBoxLayout(), QHBoxLayout()
        head.addWidget(self.preview, stretch=1)
        head.addWidget(close)
        ways.setSpacing(6)
        for name, request in _WAYS:
            ways.addWidget(PillButton(name, lambda request=request: self._choose(request)))
        ways.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 16, 20)  # with room for the shadow
        layout.setSpacing(6)
        layout.addLayout(head)
        layout.addLayout(ways)
        self._over = QTimer(self)
        self._over.setSingleShot(True)
        self._over.setInterval(_STAYS)
        self._over.timeout.connect(self.hide)
        stage.installEventFilter(self)
        stage.went_down.connect(self._place)

    def show_text(self, text):
        self._text = text
        start = " ".join(text[:400].split())
        if len(start) > 56:
            start = start[:56].rsplit(" ", 1)[0].rstrip(" .,;:") + "…"
        self.preview.setText(f"Copied: “{start}”")
        self.show()
        self._place()
        self.raise_()
        self._over.start()

    def _choose(self, request):
        self.hide()
        self.chosen.emit(request + self._text[:800])

    def _place(self):
        stage = self.parentWidget()
        wide, tall = min(stage.width() - 16, max(400, self.sizeHint().width())), self.sizeHint().height()
        self.setGeometry(max(8, column_side(stage.width()) - 24), stage.height() - stage.strip() - tall, wide, tall)

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self._place()
        return super().eventFilter(watched, event)

    def enterEvent(self, event):
        super().enterEvent(event)
        self._over.stop()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._over.start()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            paint_card(painter, QRectF(self.rect()).adjusted(10, 8, -10, -12), 16)
        finally:
            painter.end()

    def mousePressEvent(self, event):
        event.accept()  # not through to what lies below
