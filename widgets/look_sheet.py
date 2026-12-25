"""Name, voice and colour."""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPen
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from memory.config_manager import AVAILABLE_VOICES, DEFAULT_VOICE
from theme import C, DEFAULT_UI_COLOR
from widgets.icons import PillButton
from widgets.sheet import Sheet
from widgets.ui_kit import field, label, push

_RING = 14
_STEP = 5 / 360  # one press of an arrow key


class HueWheel(QWidget):
    """A ring of all hues. Drag the handle or use the arrow keys."""

    hue_picked = pyqtSignal(str)     # while dragging
    hue_committed = pyqtSignal(str)  # the handle was let go

    def __init__(self, initial_hex=DEFAULT_UI_COLOR, parent=None):
        super().__init__(parent)
        self.setFixedSize(116, 116)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Colour")
        self._hue, self._drag = 0.0, False
        self.set_color(initial_hex)

    def color(self):
        return QColor.fromHsvF(self._hue % 1.0, 1.0, 1.0).name()

    def set_color(self, hex_colour):
        colour = QColor((hex_colour or "").strip())
        if colour.isValid() and colour.hsvHueF() >= 0:
            self._hue = colour.hsvHueF()
            self.update()

    def _turn_to(self, position):
        middle = QRectF(self.rect()).center()
        self._hue = (math.atan2(middle.y() - position.y(), position.x() - middle.x()) / (2 * math.pi)) % 1.0
        self.update()
        self.hue_picked.emit(self.color())

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            ring = QRectF(self.rect()).adjusted(_RING, _RING, -_RING, -_RING)
            middle = ring.center()
            hues = QConicalGradient(middle, 0)
            for degrees in range(0, 361, 20):  # as soft as the interface shows them, not in full force
                hues.setColorAt(degrees / 360, QColor.fromHsvF((degrees % 360) / 360, .62, .92))
            painter.setPen(QPen(QBrush(hues), _RING))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(ring)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(C.PRI))  # what the interface makes of it
            painter.drawEllipse(ring.adjusted(22, 22, -22, -22))
            angle, radius = self._hue * 2 * math.pi, ring.width() / 2
            handle = QPointF(middle.x() + radius * math.cos(angle), middle.y() - radius * math.sin(angle))
            if self.hasFocus():
                painter.setPen(QPen(QColor(C.PRI), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(handle, 12, 12)
            painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
            painter.setBrush(QColor("white"))
            painter.drawEllipse(handle, 8.5, 8.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor.fromHsvF(self._hue % 1.0, .62, .92))
            painter.drawEllipse(handle, 5.5, 5.5)
        finally:
            painter.end()

    def mousePressEvent(self, event):
        self._drag = True
        self._turn_to(event.position())

    def mouseMoveEvent(self, event):
        if self._drag:
            self._turn_to(event.position())

    def mouseReleaseEvent(self, _event):
        if self._drag:
            self._drag = False
            self.hue_committed.emit(self.color())

    def keyPressEvent(self, event):
        turn = {Qt.Key.Key_Left: _STEP, Qt.Key.Key_Up: _STEP,
                Qt.Key.Key_Right: -_STEP, Qt.Key.Key_Down: -_STEP}.get(event.key())
        if turn is None:
            super().keyPressEvent(event)
            return
        self._hue = (self._hue + turn) % 1.0
        self.update()
        self.hue_picked.emit(self.color())
        self.hue_committed.emit(self.color())


class LookSheet(Sheet):
    """`preview(colour)` shows a colour on the whole interface before it is saved."""

    saved = pyqtSignal(str, str, str, str)  # name of the assistant, of the user, colour, voice

    def __init__(self, parent, assistant_name, user_name, colour, voice, preview):
        super().__init__(parent, "Name, voice and colour", width=460)
        self._before = self._colour = (colour or DEFAULT_UI_COLOR).strip().lower()
        self._preview, self._voice = preview, voice if voice in AVAILABLE_VOICES else DEFAULT_VOICE

        names = QHBoxLayout()
        names.setSpacing(14)
        self.name, self.user = QLineEdit(assistant_name), QLineEdit(user_name)
        self.user.setPlaceholderText("Optional")
        for text, editor in (("Its name", self.name), ("Your name", self.user)):
            column = QVBoxLayout()
            column.setSpacing(8)
            field(column, text, editor)
            names.addLayout(column)
        self.body.addLayout(names)

        self.body.addSpacing(8)
        self.body.addWidget(label("Voice"))
        self.voices = QButtonGroup(self)
        line = QHBoxLayout()
        line.setSpacing(6)
        for number, one in enumerate(AVAILABLE_VOICES):
            pill = PillButton(one)
            pill.setCheckable(True)
            self.voices.addButton(pill, number)
            line.addWidget(pill)
        line.addStretch()
        self.voices.idToggled.connect(self._pick_voice)
        self.voices.button(AVAILABLE_VOICES.index(self._voice)).setChecked(True)
        self.body.addLayout(line)
        self.body.addWidget(label("Another voice starts a new conversation.", "hint"))

        self.body.addSpacing(8)
        self.body.addWidget(label("Colour"))
        self.wheel = HueWheel(self._colour)
        self.wheel.hue_picked.connect(self._write)
        self.wheel.hue_committed.connect(self._show)
        self.code = QLineEdit(self._colour)
        self.code.setAccessibleName("Colour as a code")
        self.code.setMaxLength(7)
        self.code.textEdited.connect(self._typed)
        beside = QVBoxLayout()
        beside.setSpacing(8)
        beside.addStretch()
        beside.addWidget(label("Turn the ring, or type a code such as #ff8800.", "hint"))
        beside.addWidget(self.code)
        beside.addWidget(push("Use the standard colour", lambda: self._take(DEFAULT_UI_COLOR)))
        beside.addStretch()
        colours = QHBoxLayout()
        colours.setSpacing(18)
        colours.addWidget(self.wheel)
        colours.addLayout(beside, stretch=1)
        self.body.addLayout(colours)

        self.primary = push("Save", self._save, "primary")
        self.footer.addStretch()
        self.footer.addWidget(push("Cancel", self.leave))
        self.footer.addWidget(self.primary)

    def _pick_voice(self, number, on):
        self.voices.button(number).show_as(kind="on" if on else "plain")
        if on:
            self._voice = AVAILABLE_VOICES[number]

    def _write(self, colour):
        self._colour = colour
        self.code.setText(colour)

    def _show(self, colour):
        self._colour = colour
        self._preview(colour)
        self.wheel.update()

    def _take(self, colour):
        self._write(colour)
        self.wheel.set_color(colour)
        self._show(colour)

    def _typed(self, text):
        if len(text.strip()) == 7 and QColor(text.strip()).isValid():
            self.wheel.set_color(text)
            self._show(text.strip().lower())

    def leave(self):
        if self._colour != self._before:
            self._preview(self._before)
        self.dismiss()

    def _save(self):
        self.saved.emit(self.name.text().strip(), self.user.text().strip(), self._colour, self._voice)
        self.dismiss()
