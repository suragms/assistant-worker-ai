"""Click-through marks drawn on screen: shapes, underlines, text and free drawings.

The mark draws itself in, pulses twice and then rests with no timer running. The
window covers only the mark and its caption, not the whole monitor.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from theme import C, qcol
from widgets import motion
from widgets.screens import Placement

SHAPES = ("box", "circle", "arrow", "underline", "text", "draw")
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
        self.caption_area = None  # where the caption is, so other marks can avoid it
        self._mark = None  # (outline path, head path or None, caption box, caption), window coordinates
        self._progress = 1.0
        self._animation = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._leave)

    def annotate(self, bounds, shape="box", caption="", seconds=6, points=(), avoid=()):
        """`bounds` is (left, top, right, bottom) in physical screen pixels, `points` likewise.

        `avoid` holds caption areas of other marks, in Qt desktop coordinates.
        """
        place = Placement.of(bounds)
        if place is None:
            return  # Never point at the wrong monitor.
        left, top, right, bottom = bounds
        start, end = place.local(left, top), place.local(right, bottom)
        target = QRectF(start.x(), start.y(), max(8, end.x() - start.x()), max(8, end.y() - start.y()))
        self._stop_motion()
        window = self._lay_out(target, shape if shape in SHAPES else "box", str(caption)[:160], place.area,
                               [place.local(*point) for point in points],
                               [QRectF(area).translated(-place.origin) for area in avoid])
        self.setGeometry(window.translated(place.origin.toPoint()))
        if self.caption_area is not None:
            self.caption_area.translate(place.origin)
        self.setWindowOpacity(1.0)
        self._progress = 0.0
        self.show()
        self._exclude_from_capture()
        self._animation = motion.animate(self, 1500, self._step, self._arrived, linear=True)
        self.update()
        self.timer.start(int(seconds * 1000))

    def _lay_out(self, target, shape, caption, monitor, points=(), avoid=()):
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
        elif shape == "underline":
            low = target.bottom() + 4
            outline.moveTo(target.left(), low)
            outline.quadTo(QPointF(target.center().x(), low + 5), QPointF(target.right(), low - 1))
        elif shape == "draw" and points:
            outline.moveTo(points[0])
            for here, following in zip(points[1:], points[2:]):
                outline.quadTo(here, (here + following) / 2)  # rounds the corners
            outline.lineTo(points[-1])
        elif shape != "text":
            outline.addRoundedRect(padded, 10, 10)

        window = padded if outline.isEmpty() else outline.boundingRect()
        window = window.adjusted(-_PULSE - 4, -_PULSE - 4, _PULSE + 4, _PULSE + 4)
        if head:
            window = window.united(head.boundingRect().adjusted(-6, -6, 6, 6))
        box = None
        if caption:
            text = QFontMetrics(self._font()).boundingRect(
                0, 0, int(min(340, monitor.width() - 48)), 400, int(Qt.TextFlag.TextWordWrap), caption)
            width, height = text.width() + 30, text.height() + 16
            box = self._caption_box(padded, width, height, monitor, avoid,
                                    outline.boundingRect() if head else None, over=shape == "text")
            window = window.united(box.adjusted(-3, -3, 3, 3))
        self.caption_area = QRectF(box) if box else None
        window = window.intersected(monitor).toAlignedRect()
        shift = QPointF(-window.x(), -window.y())
        outline.translate(shift)
        if head:
            head.translate(shift)
        self._mark = (outline, head, box.translated(shift) if box else None, caption)
        return window

    @staticmethod
    def _caption_box(mark, width, height, monitor, avoid, arrow, over):
        """Below the mark if possible, else above or beside it, off other captions."""
        left = mark.left()
        spots = [(left, mark.bottom() + 12), (left, mark.top() - height - 12),
                 (mark.right() + 12, mark.top()), (left - width - 12, mark.top())]
        if arrow is not None:
            spots.insert(1, (left, arrow.top() - height - 12))
        if over:
            spots.insert(0, (mark.left() + 6, mark.top() + 6))  # text sits where it was asked for
        room = monitor.adjusted(8, 8, -8, -8)
        busy = [*avoid, *([arrow] if arrow is not None else [])]
        boxes = []
        for x, y in spots:
            x = max(room.left(), min(x, room.right() - width))
            y = max(room.top(), min(y, room.bottom() - height))
            boxes.append(QRectF(x, y, width, height))
        for box in boxes:
            if not any(box.intersects(other) for other in busy) and (over or not box.intersects(mark)):
                return box
        return boxes[0]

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
            if _DRAW_IN < self._progress < 1 and self._shape in ("box", "circle"):
                beat = ((self._progress - _DRAW_IN) / (1 - _DRAW_IN) * 2) % 1
                spread = _PULSE * beat
                area = outline.boundingRect().adjusted(-spread, -spread, spread, spread)
                painter.setPen(QPen(qcol(C.PRI, int(150 * (1 - beat))), 3))
                if self._shape == "circle":
                    painter.drawEllipse(area)
                else:
                    painter.drawRoundedRect(area, 10 + spread, 10 + spread)
            # A dark casing under a light line stays visible on any wallpaper or app.
            strokes = () if outline.isEmpty() else ((QColor(10, 12, 18, 190), 6.5), (QColor("#b9c8ff"), 3))
            for colour, width in strokes:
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


class MarkBoard(QObject):
    """All marks that are on screen now, one small window each."""

    CHECK_MS = 400

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._overlays = []
        self._shared = None  # (window handle, its place) the marks belong to
        self._watch = QTimer(self)
        self._watch.setInterval(self.CHECK_MS)
        self._watch.timeout.connect(self._check)

    def show_marks(self, marks, seconds=20, window=None):
        self.clear()
        while len(self._overlays) < len(marks):
            overlay = AnnotationOverlay()
            self._window.destroyed.connect(overlay.deleteLater)
            self._overlays.append(overlay)
        targets = [self._target(mark["bounds"]) for mark in marks]
        taken = []
        for index, (overlay, mark) in enumerate(zip(self._overlays, marks)):
            # A caption must not hide what another mark points at.
            others = [area for number, area in enumerate(targets) if area is not None and number != index]
            overlay.annotate(**mark, seconds=seconds, avoid=[*taken, *others])
            if overlay.isVisible() and overlay.caption_area is not None:
                taken.append(overlay.caption_area)
        if marks and window:
            self._shared = (window, self._place(window))
            self._watch.start()

    @staticmethod
    def _target(bounds):
        place = Placement.of(bounds)
        if place is None:
            return None
        return QRectF(place.local(*bounds[:2]), place.local(*bounds[2:])).translated(place.origin)

    def visible(self):
        return [overlay for overlay in self._overlays if overlay.isVisible()]

    def clear(self):
        self._watch.stop()
        self._shared = None
        for overlay in self._overlays:
            overlay.clear()

    @staticmethod
    def _place(window):
        """Where the window is, or None once it is closed, minimized or behind another app."""
        import os
        import win32gui
        import win32process
        if not win32gui.IsWindow(window) or win32gui.IsIconic(window):
            return None
        front = win32gui.GetForegroundWindow()
        if front and front != window and win32process.GetWindowThreadProcessId(front)[1] != os.getpid():
            return None
        return win32gui.GetWindowRect(window)

    def _check(self):
        """Marks must never keep pointing at something that has moved away."""
        if not self.visible():
            self._watch.stop()
        elif self._shared and self._place(self._shared[0]) != self._shared[1]:
            self.clear()
