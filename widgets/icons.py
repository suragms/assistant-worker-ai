"""Icons drawn with lines, so they stay sharp at any scale and follow the theme."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QAbstractButton, QPushButton

from theme import C, TEXT_FONT
from widgets.ui_kit import ink_on


# Each function draws in a 24 × 24 square with the painter's pen.

def _line(painter, *points):
    painter.drawPolyline([QPointF(x, y) for x, y in points])


def _mic(painter):
    painter.drawRoundedRect(QRectF(9, 3, 6, 11), 3, 3)
    painter.drawArc(QRectF(5.5, 5, 13, 13), 180 * 16, 180 * 16)
    _line(painter, (12, 18), (12, 21))


def _mic_off(painter):
    path = QPainterPath(QPointF(15, 10.6))
    path.lineTo(15, 6)
    path.arcTo(QRectF(9, 3, 6, 6), 0, 160)
    painter.drawPath(path)
    path = QPainterPath(QPointF(9, 9))
    path.lineTo(9, 11)
    path.arcTo(QRectF(9, 8, 6, 6), 180, 130)
    painter.drawPath(path)
    painter.drawArc(QRectF(5.5, 5, 13, 13), 180 * 16, 128 * 16)
    painter.drawArc(QRectF(5.5, 5, 13, 13), 336 * 16, 24 * 16)
    _line(painter, (12, 18), (12, 21))
    _line(painter, (4, 4), (20, 20))


def _screen(painter):
    painter.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2, 2)
    _line(painter, (8.5, 20), (15.5, 20))


def _screen_on(painter):
    _screen(painter)
    path = QPainterPath(QPointF(7.4, 10.5))
    path.quadTo(12, 5.6, 16.6, 10.5)
    path.quadTo(12, 15.4, 7.4, 10.5)
    painter.drawPath(path)
    painter.setBrush(painter.pen().color())
    painter.drawEllipse(QPointF(12, 10.5), .9, .9)


def _keyboard(painter):
    painter.drawRoundedRect(QRectF(2.5, 6, 19, 12), 2, 2)
    for y, columns in ((9.8, (6.4, 9.2, 12, 14.8, 17.6)),):
        for x in columns:
            painter.drawPoint(QPointF(x, y))
    _line(painter, (8, 14.2), (16, 14.2))


def _pause(painter):
    _line(painter, (9, 6.5), (9, 17.5))
    _line(painter, (15, 6.5), (15, 17.5))


def _play(painter):
    path = QPainterPath(QPointF(8.5, 6))
    path.lineTo(18, 12)
    path.lineTo(8.5, 18)
    path.closeSubpath()
    painter.drawPath(path)


def _stop(painter):
    painter.setBrush(painter.pen().color())
    painter.drawRoundedRect(QRectF(7.5, 7.5, 9, 9), 1.4, 1.4)


def _close(painter):
    _line(painter, (6.5, 6.5), (17.5, 17.5))
    _line(painter, (17.5, 6.5), (6.5, 17.5))


def _send(painter):
    _line(painter, (12, 19), (12, 5.5))
    _line(painter, (6.5, 11), (12, 5.5), (17.5, 11))


def _attach(painter):
    path = QPainterPath(QPointF(18.5, 11.5))
    path.lineTo(11.6, 18.4)
    path.cubicTo(7.6, 22.2, 2.2, 16.6, 6, 12.8)
    path.lineTo(13.4, 5.4)
    path.cubicTo(16, 2.9, 19.6, 6.5, 17.1, 9.1)
    path.lineTo(10.2, 16)
    path.cubicTo(8.8, 17.3, 7, 15.4, 8.3, 14.1)
    path.lineTo(14.2, 8.2)
    painter.drawPath(path)


def _float(painter):
    """A small surface above a large one."""
    path = QPainterPath(QPointF(20.5, 9))
    path.lineTo(20.5, 6.5)
    path.quadTo(20.5, 4.5, 18.5, 4.5)
    path.lineTo(5.5, 4.5)
    path.quadTo(3.5, 4.5, 3.5, 6.5)
    path.lineTo(3.5, 17)
    path.quadTo(3.5, 19, 5.5, 19)
    path.lineTo(8.5, 19)
    painter.drawPath(path)
    painter.drawRoundedRect(QRectF(11.5, 12.5, 10, 7), 3.4, 3.4)


def _window(painter):
    painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2, 2)
    _line(painter, (3.5, 9), (20.5, 9))


def _sliders(painter):
    for y, x in ((7, 15), (12, 8.5), (17, 13)):
        _line(painter, (4, y), (x - 2.2, y))
        _line(painter, (x + 2.2, y), (20, y))
        painter.drawEllipse(QPointF(x, y), 2.2, 2.2)


def _tick_list(painter):
    for y in (6.5, 12, 17.5):
        _line(painter, (11, y), (20, y))
    for y in (6.5, 12):
        _line(painter, (4, y), (5.6, y + 1.6), (8, y - 1.6))
    painter.drawEllipse(QPointF(5.9, 17.5), 1.6, 1.6)


def _bookmark(painter):
    path = QPainterPath(QPointF(6.5, 4))
    path.lineTo(17.5, 4)
    path.lineTo(17.5, 20)
    path.lineTo(12, 15.8)
    path.lineTo(6.5, 20)
    path.closeSubpath()
    painter.drawPath(path)


def _voice(painter):
    for x, half in ((4.5, 2), (8.25, 5), (12, 8), (15.75, 5), (19.5, 2)):
        _line(painter, (x, 12 - half), (x, 12 + half))


def _collapse(painter):
    """Shrink to the orb."""
    painter.drawEllipse(QPointF(12, 12), 4, 4)
    _line(painter, (3.5, 8), (3.5, 3.5), (8, 3.5))
    _line(painter, (20.5, 16), (20.5, 20.5), (16, 20.5))


def _check(painter):
    _line(painter, (5.5, 12.5), (10, 17), (18.5, 7.5))


def _home(painter):
    _line(painter, (3.5, 11), (12, 4), (20.5, 11))
    _line(painter, (6, 10), (6, 20), (18, 20), (18, 10))
    _line(painter, (10, 20), (10, 14), (14, 14), (14, 20))


def _chat(painter):
    painter.drawRoundedRect(QRectF(3.5, 4.5, 17, 12.5), 4, 4)
    _line(painter, (8, 17), (6.5, 20.5), (12, 17))


def _agents(painter):
    painter.drawEllipse(QPointF(12, 6), 2.6, 2.6)
    painter.drawEllipse(QPointF(5.5, 17), 2.6, 2.6)
    painter.drawEllipse(QPointF(18.5, 17), 2.6, 2.6)
    _line(painter, (10.6, 8.4), (6.9, 14.6))
    _line(painter, (13.4, 8.4), (17.1, 14.6))
    _line(painter, (8.4, 17), (15.6, 17))


def _tasks(painter):
    painter.drawRoundedRect(QRectF(4, 4, 16, 16), 3, 3)
    _line(painter, (8, 12), (11, 15), (16, 9))


def _project(painter):
    for x, top in ((6, 13), (12, 8), (18, 4.5)):
        _line(painter, (x, 20), (x, top))


def _code(painter):
    _line(painter, (8.5, 7), (3.5, 12), (8.5, 17))
    _line(painter, (15.5, 7), (20.5, 12), (15.5, 17))
    _line(painter, (13.5, 5), (10.5, 19))


def _search(painter):
    painter.drawEllipse(QPointF(10.5, 10.5), 6, 6)
    _line(painter, (15, 15), (20, 20))


def _book(painter):
    painter.drawRoundedRect(QRectF(5, 3.5, 14, 17), 2, 2)
    _line(painter, (9, 3.5), (9, 20.5))
    _line(painter, (12, 8), (16, 8))


def _automation(painter):
    path = QPainterPath(QPointF(13, 3))
    for x, y in ((6, 13.5), (11, 13.5), (10, 21), (18, 10), (12.5, 10)):
        path.lineTo(x, y)
    path.closeSubpath()
    painter.drawPath(path)


def _plug(painter):
    _line(painter, (9, 3.5), (9, 8))
    _line(painter, (15, 3.5), (15, 8))
    painter.drawRoundedRect(QRectF(6, 8, 12, 7), 3, 3)
    _line(painter, (12, 15), (12, 20.5))


def _pulse(painter):
    _line(painter, (3, 12), (7, 12), (10, 5), (14, 19), (17, 12), (21, 12))


def _bell(painter):
    path = QPainterPath(QPointF(5, 17))
    path.cubicTo(7.5, 14, 6, 5, 12, 5)
    path.cubicTo(18, 5, 16.5, 14, 19, 17)
    path.closeSubpath()
    painter.drawPath(path)
    _line(painter, (10.5, 20), (13.5, 20))


def _sun(painter):
    painter.drawEllipse(QPointF(12, 12), 4, 4)
    for a, b in (((12, 3), (12, 5)), ((12, 19), (12, 21)), ((3, 12), (5, 12)), ((19, 12), (21, 12)),
                 ((5.6, 5.6), (7, 7)), ((17, 17), (18.4, 18.4)), ((18.4, 5.6), (17, 7)), ((7, 17), (5.6, 18.4))):
        _line(painter, a, b)


def _moon(painter):
    path = QPainterPath(QPointF(19, 14.5))
    path.cubicTo(13, 17, 7, 11, 9.5, 5)
    path.cubicTo(3, 7.5, 3.5, 18, 12, 19.5)
    path.cubicTo(15.5, 20, 18, 18, 19, 14.5)
    painter.drawPath(path)


def _menu(painter):
    for y in (7, 12, 17):
        _line(painter, (4.5, y), (19.5, y))


def _copy(painter):
    painter.drawRoundedRect(QRectF(8.5, 8.5, 11, 11), 2, 2)
    _line(painter, (15.5, 5), (5, 5), (5, 15.5))


def _refresh(painter):
    painter.drawArc(QRectF(5, 5, 14, 14), 40 * 16, 290 * 16)
    _line(painter, (17.5, 3.5), (17.5, 8), (13, 8))


def _trash(painter):
    _line(painter, (5, 7), (19, 7))
    _line(painter, (9.5, 7), (9.5, 4.5), (14.5, 4.5), (14.5, 7))
    _line(painter, (7, 7), (8, 20), (16, 20), (17, 7))


def _history(painter):
    painter.drawEllipse(QPointF(12, 12), 8, 8)
    _line(painter, (12, 7.5), (12, 12), (15.5, 14))


_DRAWINGS = {
    "mic": _mic, "mic_off": _mic_off, "screen": _screen, "screen_on": _screen_on, "keyboard": _keyboard,
    "pause": _pause, "play": _play, "stop": _stop, "close": _close, "send": _send, "attach": _attach,
    "float": _float, "window": _window, "sliders": _sliders, "tick_list": _tick_list, "bookmark": _bookmark,
    "voice": _voice, "collapse": _collapse, "check": _check,
    "home": _home, "chat": _chat, "agents": _agents, "tasks": _tasks, "project": _project, "code": _code,
    "search": _search, "book": _book, "automation": _automation, "plug": _plug, "pulse": _pulse, "bell": _bell,
    "sun": _sun, "moon": _moon, "menu": _menu, "copy": _copy, "refresh": _refresh, "trash": _trash,
    "history": _history,
}
NAMES = tuple(_DRAWINGS)


def draw(painter, name, rect, colour, weight=1.7):
    """Draw icon `name` into `rect`."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    side = min(rect.width(), rect.height())
    painter.translate(rect.center().x() - side / 2, rect.center().y() - side / 2)
    painter.scale(side / 24, side / 24)
    painter.setPen(QPen(colour, weight, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _DRAWINGS[name](painter)
    painter.restore()


class IconButton(QAbstractButton):
    """A round button with a drawn icon. Its name is read out and shown as a tooltip.

    kind: "plain", "on" (something is switched on), "warm" (the assistant is in it),
    "primary" (the main action) or "danger".
    """

    def __init__(self, icon, name, callback=None, kind="plain", size=36, parent=None):
        super().__init__(parent)
        self._size, self.icon_name, self.kind = size, icon, kind
        self._presence = 1.0
        self.quiet = False  # no circle until the mouse is over it
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.show_as(icon, name, kind)
        if callback is not None:
            self.clicked.connect(lambda _checked=False: callback())

    def show_as(self, icon, name, kind=None):
        """Another icon and meaning, for example microphone on or off."""
        self.icon_name = icon
        self.kind = kind or self.kind
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.update()

    def set_presence(self, presence):
        """For openings: 0 not there yet … 1 in place. It takes clicks only when it can be seen."""
        self._presence = max(0.0, min(1.0, float(presence)))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, self._presence < .6)
        self.update()

    def click(self):
        if self._presence >= .6:
            super().click()

    def sizeHint(self):
        return QSize(self._size, self._size)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def _colours(self):
        """Fill, outline and icon colour."""
        over = self.underMouse() and self.isEnabled()
        if self.kind == "primary":
            return QColor(C.PRI_DIM if over else C.PRI), None, QColor(ink_on(C.PRI))
        if self.kind == "danger":
            return QColor(C.RED) if over else QColor(C.PANEL2), QColor(C.RED), \
                QColor(ink_on(C.RED)) if over else QColor(C.RED)
        if self.kind == "on":
            return QColor(C.PRI_GHO), QColor(C.PRI), QColor(C.PRI)
        if self.kind == "warm":
            return QColor(C.PANEL2), QColor(C.ACC), QColor(C.ACC)
        if self.quiet and not over:
            return None, None, QColor(C.TEXT_DIM)
        return QColor(C.PRI_GHO if over else C.PANEL2), None, QColor(C.TEXT if self.isEnabled() else C.TEXT_DIM)

    def paintEvent(self, _event):
        if self._presence <= 0:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(self._presence * (1.0 if self.isEnabled() else .45))
            middle = self._size / 2
            painter.translate(middle, middle)
            scale = (.7 + .3 * self._presence) * (.94 if self.isDown() else 1)
            painter.scale(scale, scale)
            fill, edge, ink = self._colours()
            radius = middle - 2.5
            painter.setPen(QPen(edge, 1.4) if edge else Qt.PenStyle.NoPen)
            painter.setBrush(fill or Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), radius, radius)
            if self.hasFocus():
                painter.setPen(QPen(QColor(C.WHITE if self.kind == "primary" else C.PRI), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(0, 0), radius + 1.2, radius + 1.2)
            side = self._size * .5
            draw(painter, self.icon_name, QRectF(-side / 2, -side / 2, side, side), ink)
        finally:
            painter.end()


class PillButton(QPushButton):
    """A rounded button with words and, if it helps, an icon in front of them.

    kind: "plain" (outlined), "quiet" (only words until the mouse is over it) or "on"
    (something is switched on).
    """

    def __init__(self, text, callback=None, icon="", kind="plain", parent=None):
        super().__init__(text, parent)
        self.icon_name, self.kind, self._presence = icon, kind, 1.0
        self.setFont(QFont(TEXT_FONT, 10))
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if callback is not None:
            self.clicked.connect(lambda _checked=False: callback())

    def show_as(self, icon=None, kind=None):
        self.icon_name = self.icon_name if icon is None else icon
        self.kind = kind or self.kind
        self.update()

    def set_presence(self, presence):
        """For openings: 0 not there yet … 1 in place. It takes clicks only when it can be seen."""
        self._presence = max(0.0, min(1.0, float(presence)))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, self._presence < .6)
        self.setVisible(self._presence > 0)
        self.update()

    def sizeHint(self):
        words = QFontMetricsF(self.font()).horizontalAdvance(self.text())
        return QSize(round(words + 28 + (22 if self.icon_name else 0)), 34)

    def minimumSizeHint(self):
        return QSize(64, 34)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _event):
        if self._presence <= 0:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(self._presence * (1.0 if self.isEnabled() else .45))
            over = self.underMouse() and self.isEnabled()
            area = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
            on = self.kind == "on"
            edge = QColor(C.PRI if on or self.hasFocus() else C.BORDER_B)
            bare = self.kind == "quiet" and not self.hasFocus()
            painter.setPen(Qt.PenStyle.NoPen if bare else QPen(edge, 2 if self.hasFocus() else 1.2))
            painter.setBrush(QColor(C.PRI_GHO) if over or on else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(area, area.height() / 2, area.height() / 2)
            ink = QColor(C.PRI if on else C.TEXT if over or self.kind == "plain" else C.TEXT_MED)
            left = area.left() + 12.5
            if self.icon_name:
                draw(painter, self.icon_name, QRectF(left - 2, area.center().y() - 9, 18, 18), ink)
                left += 22
            painter.setPen(ink)
            painter.setFont(self.font())
            room = QRectF(left, area.top(), area.right() - left - 8, area.height())
            words = QFontMetricsF(self.font()).elidedText(self.text(), Qt.TextElideMode.ElideRight, room.width() + 1)
            painter.drawText(room, Qt.AlignmentFlag.AlignVCenter, words)
        finally:
            painter.end()
