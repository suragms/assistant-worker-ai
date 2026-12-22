"""Click-through marks drawn on screen: box, circle or arrow with a short caption."""
from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import QPainter, QColor, QPen, QFont, QFontMetrics
from PyQt6.QtWidgets import QWidget, QApplication

from theme import C

SHAPES = ("box", "circle", "arrow")


class AnnotationOverlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._mark = None  # (shape, QRectF in widget coordinates, caption)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)

    def annotate(self, bounds, shape="box", caption="", seconds=6):
        """`bounds` is (left, top, right, bottom) in physical screen pixels."""
        import win32api
        info = win32api.GetMonitorInfo(win32api.MonitorFromRect(tuple(int(v) for v in bounds)))
        screen = next((s for s in QApplication.screens() if s.name() == info["Device"]), None)
        if screen is None:
            return  # Never point at the wrong monitor.
        ratio = screen.devicePixelRatio()
        origin = info["Monitor"]
        left, top, right, bottom = bounds
        area = screen.geometry()
        self.setGeometry(area)
        target = QRectF((left - origin[0]) / ratio, (top - origin[1]) / ratio,
                        max(8, (right - left) / ratio), max(8, (bottom - top) / ratio))
        self._mark = (shape if shape in SHAPES else "box", target, str(caption)[:160])
        self.show()
        self._exclude_from_capture()
        self.update()
        self.timer.start(int(seconds * 1000))

    def clear(self):
        self.timer.stop()
        self._mark = None
        self.hide()

    def _exclude_from_capture(self):
        """Keep our own marks out of the pictures the model sees."""
        try:
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)
        except Exception:
            pass  # Windows older than 10 version 2004

    def paintEvent(self, event):
        if not self._mark:
            return
        shape, target, caption = self._mark
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(C.PRI), 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            padded = target.adjusted(-6, -6, 6, 6)
            if shape == "circle":
                painter.drawEllipse(padded)
            elif shape == "arrow":
                tip = QPointF(target.left(), target.center().y())
                tail = tip + QPointF(-70 if tip.x() > 80 else 70, -50 if tip.y() > 60 else 50)
                painter.drawLine(tail, tip)
                for dx, dy in ((-16, 0), (0, -16)):
                    painter.drawLine(tip, tip + QPointF(dx if tail.x() < tip.x() else -dx,
                                                        dy if tail.y() < tip.y() else -dy))
            else:
                painter.drawRoundedRect(padded, 8, 8)
            if caption:
                painter.setFont(QFont("Segoe UI", 11))
                size = QFontMetrics(painter.font()).boundingRect(caption)
                width, height = size.width() + 20, size.height() + 12
                x = max(8.0, min(target.left(), self.width() - width - 8))
                y = target.bottom() + 14
                if y + height > self.height():
                    y = max(8.0, target.top() - height - 14)
                box = QRectF(x, y, width, height)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(0, 0, 0, 215))
                painter.drawRoundedRect(box, 6, 6)
                painter.setPen(QColor("white"))
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, caption)
        finally:
            painter.end()
