"""Click-through marks drawn on screen: box, circle or arrow with a short caption.

The mark draws itself in, pulses twice and then rests with no timer running. The
window covers only the mark and its caption, not the whole monitor.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from theme import C, qcol
from widgets import motion
from widgets.screens import screen_for

SHAPES = ("box", "circle", "arrow")
_DRAW_IN = .24     # share of the entrance spent drawing the outline
_PULSE = 12        # how far a pulse spreads, in pixels


class AnnotationOverlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._shape = "box"
        self._mark = None  # (outline path, head path or None, caption box, caption), window coordinates
        self._progress = 1.0
        self._animation = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._leave)

    def annotate(self, bounds, shape="box", caption="", seconds=6):
        """`bounds` is (left, top, right, bottom) in physical screen pixels."""
        import win32api
        info = win32api.GetMonitorInfo(win32api.MonitorFromRect(tuple(int(v) for v in bounds)))
        screen = screen_for(info)
        if screen is None:
            return  # Never point at the wrong monitor.
        ratio = screen.devicePixelRatio()
        origin = info["Monitor"]
        left, top, right, bottom = bounds
        target = QRectF((left - origin[0]) / ratio, (top - origin[1]) / ratio,
                        max(8, (right - left) / ratio), max(8, (bottom - top) / ratio))
        self._stop_motion()
        window = self._lay_out(target, shape if shape in SHAPES else "box", str(caption)[:160],
                               QRectF(0, 0, screen.geometry().width(), screen.geometry().height()))
        self.setGeometry(window.translated(screen.geometry().topLeft()))
        self.setWindowOpacity(1.0)
        self._progress = 0.0
        self.show()
        self._exclude_from_capture()
        self._animation = motion.animate(self, 1500, self._step, self._arrived, linear=True)
        self.update()
        self.timer.start(int(seconds * 1000))

    def _lay_out(self, target, shape, caption, monitor):
        """Place the mark on the monitor, then return the smallest window that holds it."""
        padded = target.adjusted(-6, -6, 6, 6)
        self._shape = shape
        outline, head = QPainterPath(), None
        if shape == "circle":
            outline.addEllipse(padded)
        elif shape == "arrow":
            tip = QPointF(target.left() - 4, target.center().y())
            side = -1 if tip.x() > 90 else 1
            if side > 0:
                tip.setX(target.right() + 4)
            rise = -1 if tip.y() > 80 else 1
            tail = tip + QPointF(side * 78, rise * 58)
            bend = tip + QPointF(side * 58, rise * 2)
            outline.moveTo(tail)
            outline.quadTo(bend, tip)
            angle = math.atan2(tip.y() - bend.y(), tip.x() - bend.x())
            head = QPainterPath()
            for number, turn in enumerate((2.55, 0, -2.55)):
                point = tip + QPointF(math.cos(angle + turn), math.sin(angle + turn)) * (15 if turn else 0)
                head.lineTo(point) if number else head.moveTo(point)
        else:
            outline.addRoundedRect(padded, 10, 10)

        window = outline.boundingRect().adjusted(-_PULSE - 4, -_PULSE - 4, _PULSE + 4, _PULSE + 4)
        if head:
            window = window.united(head.boundingRect().adjusted(-6, -6, 6, 6))
        box = None
        if caption:
            text = QFontMetrics(self._font()).boundingRect(
                0, 0, int(min(340, monitor.width() - 48)), 400, int(Qt.TextFlag.TextWordWrap), caption)
            width, height = text.width() + 30, text.height() + 16
            x = max(8.0, min(padded.left(), monitor.width() - width - 8))
            y = padded.bottom() + 12
            if y + height > monitor.height() - 8:
                y = max(8.0, padded.top() - height - 12)
            box = QRectF(x, y, width, height)
            if head and box.intersects(outline.boundingRect()):
                box.moveTop(max(8.0, outline.boundingRect().top() - height - 12))
            window = window.united(box.adjusted(-3, -3, 3, 3))
        window = window.intersected(monitor).toAlignedRect()
        shift = QPointF(-window.x(), -window.y())
        outline.translate(shift)
        if head:
            head.translate(shift)
        self._mark = (outline, head, box.translated(shift) if box else None, caption)
        return window

    @staticmethod
    def _font():
        return QFont("Segoe UI", 11)

    # ── Motion ───────────────────────────────────────────────────────────────

    def _step(self, value):
        self._progress = value
        self.update()

    def _arrived(self):
        self._animation = None

    def _stop_motion(self):
        self.timer.stop()
        motion.stop(self._animation)
        self._animation = None

    def _leave(self):
        motion.stop(self._animation)
        self._animation = motion.animate(self, 160, lambda value: self.setWindowOpacity(1 - value), self.clear)

    def clear(self):
        self._stop_motion()
        self._mark = None
        self.hide()

    def hideEvent(self, event):
        self._stop_motion()
        super().hideEvent(event)

    def _exclude_from_capture(self):
        """Keep our own marks out of the pictures the model sees."""
        try:
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)
        except Exception:
            pass  # Windows older than 10 version 2004

    # ── Painting ─────────────────────────────────────────────────────────────

    def paintEvent(self, event):
        if not self._mark:
            return
        outline, head, box, caption = self._mark
        drawn = min(1.0, self._progress / _DRAW_IN)
        drawn = 1 - (1 - drawn) ** 3
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if _DRAW_IN < self._progress < 1 and not head:
                beat = ((self._progress - _DRAW_IN) / (1 - _DRAW_IN) * 2) % 1
                spread = _PULSE * beat
                area = outline.boundingRect().adjusted(-spread, -spread, spread, spread)
                painter.setPen(QPen(qcol(C.PRI, int(150 * (1 - beat))), 3))
                if self._shape == "circle":
                    painter.drawEllipse(area)
                else:
                    painter.drawRoundedRect(area, 10 + spread, 10 + spread)
            # A dark casing under a light line stays visible on any wallpaper or app.
            for colour, width in ((QColor(10, 12, 18, 190), 6.5), (QColor("#b9c8ff"), 3)):
                pen = QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                           Qt.PenJoinStyle.RoundJoin)
                if drawn < 1:
                    length = outline.length() / width
                    pen.setDashPattern([max(.01, length * drawn), length * 2])
                painter.setPen(pen)
                painter.drawPath(outline)
                if head and drawn >= .9:
                    pen.setStyle(Qt.PenStyle.SolidLine)
                    painter.setPen(pen)
                    painter.drawPath(head)
            if box:
                painter.setOpacity(drawn)
                painter.setPen(QPen(QColor(255, 255, 255, 60), 1))
                painter.setBrush(QColor(16, 19, 27, 240))
                painter.drawRoundedRect(box, 10, 10)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#b9c8ff"))
                painter.drawRoundedRect(QRectF(box.left() + 8, box.top() + 9, 3, box.height() - 18), 1.5, 1.5)
                painter.setFont(self._font())
                painter.setPen(QColor("white"))
                painter.drawText(box.adjusted(19, 8, -9, -8), int(Qt.TextFlag.TextWordWrap), caption)
        finally:
            painter.end()
