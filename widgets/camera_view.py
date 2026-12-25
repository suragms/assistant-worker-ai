"""What the camera sees, in a corner of the main window, for as long as it is on."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from theme import C
from widgets.icons import IconButton

_WIDE, _TALLEST = 240, 320
_ABOVE_LINE = 64  # the line's own row under a conversation, and some air


class CameraView(QWidget):
    turned_off = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.hide()
        self.setAccessibleName("What the camera sees")
        self._picture = QPixmap()
        self._off = IconButton("close", "Turn the camera off", self._turn_off, size=28, parent=self)
        self._over = QTimer(self)
        self._over.setSingleShot(True)
        self._over.timeout.connect(self.hide)
        parent.installEventFilter(self)

    def show_frame(self, data, seconds=0):
        """A picture as JPEG bytes. With `seconds` it goes away by itself, for a single photo."""
        picture = QPixmap()
        if not picture.loadFromData(data):
            return
        self._picture = picture
        tall = min(_TALLEST, round(_WIDE * picture.height() / picture.width()))
        if self.isHidden() or tall != self.height():
            self.resize(_WIDE, tall)
            self._place()
            self.show()
            self.raise_()
        self._over.stop()
        if seconds:
            self._over.start(seconds * 1000)
        self.update()

    def _turn_off(self):
        self.hide()
        self.turned_off.emit()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and watched is self.parentWidget():
            self._place()
        return super().eventFilter(watched, event)

    def _place(self):
        area = self.parentWidget().size()
        self.move(area.width() - self.width() - 16, max(8, area.height() - self.height() - _ABOVE_LINE))
        self._off.move(self.width() - self._off.width() - 6, 6)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
            area = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
            frame = QPainterPath()
            frame.addRoundedRect(area, 14, 14)
            painter.setClipPath(frame)
            fitted = QRectF(self._picture.rect())
            fitted.setSize(fitted.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding))
            fitted.moveCenter(area.center())
            painter.drawPixmap(fitted, self._picture, QRectF(self._picture.rect()))
            painter.setClipping(False)
            painter.setPen(QPen(QColor(C.BORDER_B), 1))
            painter.drawPath(frame)
        finally:
            painter.end()
