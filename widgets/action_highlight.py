"""Non-intrusive target element highlight box drawn on screen around active element during action execution."""
from __future__ import annotations

from typing import Optional, Tuple, Union
from PyQt6.QtCore import Qt, QTimer, QRectF
from PyQt6.QtGui import QPainter, QColor, QPen
from PyQt6.QtWidgets import QWidget, QApplication

from theme import C


class ActionHighlight(QWidget):
    """Floating transparent highlight box drawn over target elements on screen."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self._color = QColor("#00E5FF")  # Neon cyan accent by default
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def highlight(
        self,
        bounds: Tuple[int, int, int, int],
        color: Optional[str] = None,
        duration_ms: int = 800,
    ) -> None:
        """
        Highlight target bounds (left, top, right, bottom) on screen.
        Handles multi-monitor DPI scaling gracefully.
        """
        if not bounds or len(bounds) < 4:
            return

        left, top, right, bottom = bounds[0], bounds[1], bounds[2], bounds[3]
        width = max(10, right - left)
        height = max(10, bottom - top)

        if color:
            self._color = QColor(color)
        else:
            self._color = QColor("#00E5FF")

        # DPI / Screen resolution calculation
        try:
            import win32api
            info = win32api.GetMonitorInfo(win32api.MonitorFromRect((left, top, right, bottom)))
            screen = next((s for s in QApplication.screens() if s.name() == info["Device"]), None)
            if screen is not None:
                ratio = screen.devicePixelRatio()
                origin = info["Monitor"]
                x = screen.geometry().left() + int((left - origin[0]) / ratio)
                y = screen.geometry().top() + int((top - origin[1]) / ratio)
                w = max(12, int(width / ratio) + 8)
                h = max(12, int(height / ratio) + 8)
                self.setGeometry(x - 4, y - 4, w, h)
            else:
                self.setGeometry(left - 4, top - 4, width + 8, height + 8)
        except Exception:
            self.setGeometry(left - 4, top - 4, width + 8, height + 8)

        self.show()
        self.timer.start(duration_ms)

    def clear(self) -> None:
        self.timer.stop()
        self.hide()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(self._color, 2, Qt.PenStyle.SolidLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 6, 6)
        finally:
            painter.end()
