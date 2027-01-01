"""Short texts that the assistant's surfaces paint, move and fade themselves."""
from __future__ import annotations

from math import ceil

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QTextLayout, QTextOption
from PyQt6.QtWidgets import QWidget

from core import i18n
from theme import C, TEXT_FONT


class Words(QWidget):
    """Plain text in one or more styles. Longer texts keep their newest lines in view."""

    def __init__(self, parent=None, size=11, family=TEXT_FONT):
        super().__init__(parent)
        self._font = QFont(family, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._parts, self._most, self._presence = (), 3, 1.0
        self._laid_out, self._wide = (None, []), None
        self._language = i18n.language()

    def show_parts(self, *parts, most=3):
        """Each part is (text, palette colour, bold). Only the last `most` lines are shown."""
        if (parts, most) != (self._parts, self._most):
            self._parts, self._most = parts, most
            self._laid_out, self._wide = (None, []), None
            self.setAccessibleName("\n".join(text for text, _, _ in parts))
            self.update()

    def text(self):
        return self.accessibleName()

    def set_presence(self, presence):
        self._presence = presence
        self.setVisible(presence > 0)
        self.update()

    def _lines(self, width):
        """[(layout, line number, colour, height)] that fit the width."""
        if self._language != i18n.language():
            self._language, self._wide, self._laid_out = i18n.language(), None, (None, [])
        if self._laid_out[0] == width:
            return self._laid_out[1]
        found = []
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        for text, colour, bold in self._parts:
            font = QFont(self._font)
            font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            layout = QTextLayout(i18n.translate(text).replace("\n", "\u2028"), font)
            layout.setTextOption(option)
            tall = QFontMetricsF(font).height() * 1.12
            layout.beginLayout()
            while (line := layout.createLine()).isValid():
                line.setLineWidth(max(40, width))
                line.setPosition(QPointF(0, 0))
                found.append((layout, layout.lineCount() - 1, colour, tall))
            layout.endLayout()
        self._laid_out = (width, found[-self._most:])
        return self._laid_out[1]

    def wide(self):
        """Width of the longest line when nothing wraps."""
        if self._language != i18n.language():
            self._language, self._wide, self._laid_out = i18n.language(), None, (None, [])
        if self._wide is None:
            self._wide = ceil(max((layout.lineAt(number).naturalTextWidth()
                                   for layout, number, _, _ in self._lines(9999)), default=0)) + 1
        return self._wide

    def tall(self, width):
        return round(sum(height for _, _, _, height in self._lines(width)))

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setOpacity(self._presence)
            top = 0.0
            for layout, number, colour, height in self._lines(self.width()):
                painter.setPen(QColor(getattr(C, colour)))
                layout.lineAt(number).draw(painter, QPointF(0, top))
                top += height
        finally:
            painter.end()
