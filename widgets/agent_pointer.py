"""The assistant's own pointer: shows where it is going, without moving the user's mouse."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget

from widgets import motion
from widgets.screens import Placement

_ARROW = QPolygonF([QPointF(*p) for p in ((0, 0), (0, 21), (5.6, 16.4), (9.4, 25), (13.4, 23.2), (9.6, 14.8), (17, 14.4))])
# The window starts past the tip, so it never covers the point that is about to be clicked.
_CLEAR = 3
_REST_MS = 1600


class AgentPointer(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(26, 32)
        self._animation = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def travel(self, end, seconds, start=None):
        """Go to `end`, from `start` when it is on the same monitor. Physical pixels."""
        place = Placement.of((*end, end[0] + 1, end[1] + 1))
        if place is None:
            return
        goal = place.local(*end)
        begin = place.local(*start) if start else goal
        if not place.area.contains(begin):
            begin = goal  # came from another monitor: appear on this one
        motion.stop(self._animation)
        offset = place.origin + QPointF(_CLEAR, _CLEAR)
        self.move((begin + offset).toPoint())
        self.show()
        self._exclude_from_capture()
        self.raise_()
        self._animation = motion.animate(
            self, int(seconds * 1000), lambda t: self.move((begin + (goal - begin) * t + offset).toPoint()),
            self._arrived)
        self.timer.start(int(seconds * 1000) + _REST_MS)

    def _arrived(self):
        self._animation = None

    def hideEvent(self, event):
        motion.stop(self._animation)
        self._animation = None
        self.timer.stop()
        super().hideEvent(event)

    def _exclude_from_capture(self):
        try:
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)
        except Exception:
            pass  # Windows older than 10 version 2004

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(2, 2)
            painter.setPen(QPen(QColor(10, 12, 18, 220), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin))
            painter.drawPolygon(_ARROW)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#b9c8ff"))
            painter.drawPolygon(_ARROW)
        finally:
            painter.end()
