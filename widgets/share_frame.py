"""The sharing frame: a thin line around what the assistant can see.

It is cool while the assistant looks and warm while it acts. Four narrow windows carry
it, so nothing lies over the shared app itself; they let every click through and stay out
of the assistant's own pictures. While a window is being moved the line is gone, and it
comes back where the window stops.
"""
from __future__ import annotations

from PyQt6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from theme import C, qcol
from widgets import motion
from widgets.screens import OVERLAY, Placement, hide_from_capture, in_front, visible_edges
from widgets.ui_kit import ink_on

SCREENS = "screens"           # the target for the whole desktop
CHECK_MS = 120
_LINE, _CASING = 2.5, 5.0     # the line, and the edge that sets it off from any colour behind it
_GAP = 2                      # between the shared window and the line
_RADIUS = 10
_BAND = 16                    # how far a side reaches inwards; a round corner fits into it
_SMALLEST = 4 * _BAND
_DRAW = 320                   # milliseconds for the way around


class _Side(QWidget):
    """One of the four windows. It shows its part of the whole line."""

    def __init__(self, line):
        super().__init__(None, OVERLAY)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._line = line

    def showEvent(self, event):
        super().showEvent(event)
        hide_from_capture(self)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.translate(-QPointF(self.pos()))
            self._line.paint(painter)
        finally:
            painter.end()


def _half(area, side):
    """From the middle of the lower edge around the left (-1) or right (1) to the middle of the upper one."""
    middle, x = area.center().x(), area.left() if side < 0 else area.right()
    low, high, bend = area.bottom(), area.top(), x - side * _RADIUS
    path = QPainterPath(QPointF(middle, low))
    path.lineTo(bend, low)
    path.quadTo(QPointF(x, low), QPointF(x, low - _RADIUS))
    path.lineTo(x, high + _RADIUS)
    path.quadTo(QPointF(x, high), QPointF(bend, high))
    path.lineTo(middle, high)
    return path


class _Line:
    """The line around one rectangle, in Qt desktop coordinates."""

    def __init__(self):
        self.sides = [_Side(self) for _ in range(4)]
        self.drawn, self.warm, self.fits = 1.0, False, False
        self._halves, self._whole = (), QPainterPath()

    def place(self, area, screen):
        """Close around `area`, but never beyond the screen it is on."""
        edge = _CASING / 2 + .5
        line = area.adjusted(-_GAP, -_GAP, _GAP, _GAP).intersected(screen.adjusted(edge, edge, -edge, -edge))
        self._whole = QPainterPath()
        if min(line.width(), line.height()) < _SMALLEST:
            return False
        self._halves = _half(line, -1), _half(line, 1)
        self._whole.addPath(self._halves[0])
        self._whole.connectPath(self._halves[1].toReversed())
        self._whole.closeSubpath()
        box = line.adjusted(-edge, -edge, edge, edge).toAlignedRect()
        between = box.adjusted(0, _BAND, 0, -_BAND)
        for side, spot in zip(self.sides, (
                QRect(box.left(), box.top(), box.width(), _BAND),
                QRect(box.left(), box.bottom() + 1 - _BAND, box.width(), _BAND),
                QRect(between.left(), between.top(), _BAND, between.height()),
                QRect(between.right() + 1 - _BAND, between.top(), _BAND, between.height()))):
            side.setGeometry(spot)
        return True

    def update(self):
        for side in self.sides:
            side.update()

    def paint(self, painter):
        colour = C.ACC if self.warm else C.PRI
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for ink, width in ((qcol(ink_on(colour), 130), _CASING), (QColor(colour), _LINE)):
            pen = QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
            for path in self._halves if self.drawn < 1 else (self._whole,):
                if self.drawn < 1:
                    length = path.length() / width
                    pen.setDashPattern([max(.01, length * self.drawn), length * 2])
                painter.setPen(pen)
                painter.drawPath(path)


class ShareFrame(QObject):
    """Keeps the line around what is shared. `above` is a window the line must not lie over."""

    moved_on = pyqtSignal()  # the shared window is not the one in use any more

    def __init__(self, window, above):
        super().__init__(window)
        self._window, self._above = window, above
        self._target = None    # a window's handle, SCREENS, or None while nothing can be seen
        self._wanted = True
        self._areas = ()       # what there was to frame at the last look
        self._placed = ()      # where the line is ready to be shown
        self._frames = []
        self._warm = False
        self._animation = None
        self._watch = QTimer(self)
        self._watch.setInterval(CHECK_MS)
        self._watch.timeout.connect(self._look)

    def edges(self):
        return [side for line in self._frames for side in line.sides]

    def follow(self, target):
        """What the assistant can see from now on: a window, SCREENS, or None for nothing."""
        if target == self._target:
            return
        self._target = target
        self._start()

    def set_wanted(self, wanted):
        """The user's own choice, from the settings."""
        if wanted != self._wanted:
            self._wanted = wanted
            self._start()

    def act(self, acting):
        """Warm while the assistant does something there, cool while it only looks."""
        if acting != self._warm:
            self._warm = acting
            for line in self._frames:
                line.warm = acting
                line.update()

    def _start(self):
        self._hide()
        self._areas = ()
        if self._target is None or not self._wanted:
            self._watch.stop()
            return
        self._watch.start()
        self._areas = self._where()
        if self._areas and self._show():
            self._animation = motion.animate(self, _DRAW, self._draw, self._drawn)

    def _where(self):
        """Every rectangle to frame, with the screen it is on; empty while there is none in view."""
        if self._target == SCREENS:
            return tuple((QRectF(screen.availableGeometry()),) * 2 for screen in QApplication.screens())
        if in_front(self._target) is None:
            return ()
        bounds = visible_edges(self._target)
        place = Placement.of(bounds)
        return ((place.rect(bounds), place.area.translated(place.origin)),) if place is not None else ()

    def _look(self):
        areas = self._where()
        changed, self._areas = areas != self._areas, areas
        if changed or not areas:
            self._hide()
            if changed and not areas:
                self.moved_on.emit()
        else:
            self._show()

    def _show(self):
        """True when the line can be seen now."""
        if self._areas != self._placed:
            self._placed = self._areas
            while len(self._frames) < len(self._areas):
                line = _Line()
                line.warm = self._warm
                self._frames.append(line)
                for side in line.sides:
                    self._window.destroyed.connect(side.deleteLater)
            for number, line in enumerate(self._frames):
                line.fits = number < len(self._areas) and line.place(*self._areas[number])
        shown = [side for line in self._frames if line.fits for side in line.sides]
        if not shown or self._crossed(shown):
            self._hide()
            return False
        if not shown[0].isVisible():
            for side in shown:
                side.show()
                side.update()
            self._above.raise_()
        return True

    @staticmethod
    def _crossed(sides):
        """The line is always on top. It must not run across a window of the assistant that is in use."""
        def on_top(window):
            return bool(window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        active = QApplication.activeWindow()
        if active is None or on_top(active):
            return False
        return any(side.geometry().intersects(window.frameGeometry())
                   for window in QApplication.topLevelWidgets() if window.isVisible() and not on_top(window)
                   for side in sides)

    def _hide(self):
        motion.stop(self._animation)
        self._animation = None
        for line in self._frames:
            line.drawn = 1.0
            for side in line.sides:
                side.hide()

    def _draw(self, amount):
        for line in self._frames:
            line.drawn = amount
            line.update()

    def _drawn(self):
        self._animation = None
