"""Small shared pieces for the assistant's floating surfaces and dialogs."""
from __future__ import annotations

import re
import unicodedata

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionComboBox, QStylePainter
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QVBoxLayout,
    QWidget)

from core import i18n
from theme import C, own_title_bar, qcol
from widgets import motion


def ink_on(background: str) -> str:
    """Readable text colour on an accent fill, in either theme."""
    colour = QColor(background)
    bright = .299 * colour.red() + .587 * colour.green() + .114 * colour.blue()
    return "#14171d" if bright > 140 else "#ffffff"


# Characters that reorder what is written around them, so code can read as something else.
_REORDERING = frozenset(map(chr, (0x061C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))))
_WIDEST_WORD = 40


def readable(text: str) -> str:
    """Text to be agreed to, as it will be read: nothing hidden or reordered, and no word too wide to wrap.

    A label cuts off a word wider than itself, so long words are given places to break, after the
    separators of a path or an address first.
    """
    text = str(text).replace("\r\n", "\n").replace("\t", "    ")
    text = "".join(f"<U+{ord(c):04X}>" if c != "\n" and (c in _REORDERING or unicodedata.category(c) == "Cc")
                   else c for c in text)

    def room_to_wrap(word):
        word = word.group()
        if len(word) <= _WIDEST_WORD:
            return word
        word = re.sub(r"([\\/&?=,;])(?=.)", "\\1\u200b", word)
        return re.sub(f"[^\u200b]{{{_WIDEST_WORD}}}(?=[^\u200b])", "\\g<0>\u200b", word)

    return re.sub(r"\S+", room_to_wrap, text)


def sheet() -> str:
    """Style sheet for dialogs and floating cards, built from the live palette."""
    return f"""
        QDialog, QScrollArea, QWidget#page {{ background: {C.BG}; border: none; }}
        QLabel {{ color: {C.TEXT}; background: transparent; border: none; font: 10pt "Segoe UI"; }}
        QLabel[role="title"] {{ font: 600 15pt "Segoe UI"; }}
        QLabel[role="section"] {{ color: {C.TEXT_MED}; font: 600 10pt "Segoe UI"; }}
        QLabel[role="hint"] {{ color: {C.TEXT_DIM}; font: 9pt "Segoe UI"; }}
        QLabel[role="error"] {{ color: {C.RED}; font: 9pt "Segoe UI"; }}
        QFrame#card {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: 12px; }}
        QLineEdit, QComboBox {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER_B};
            border-radius: 8px; padding: 0 10px; min-height: 34px; font: 10pt "Segoe UI";
            selection-background-color: {C.PRI}; selection-color: {ink_on(C.PRI)}; }}
        QLineEdit:focus, QComboBox:focus {{ border: 2px solid {C.PRI}; padding: 0 9px; }}
        QComboBox::drop-down {{ border: none; width: 28px; }}
        QComboBox QAbstractItemView {{ color: {C.TEXT}; background: {C.PANEL2};
            selection-background-color: {C.PRI_GHO}; selection-color: {C.TEXT}; }}
        QPushButton {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER_B};
            border-radius: 8px; padding: 0 14px; min-height: 32px; font: 10pt "Segoe UI"; }}
        QPushButton:hover {{ background: {C.PRI_GHO}; }}
        QPushButton:focus {{ border: 2px solid {C.PRI}; padding: 0 13px; }}
        QPushButton[kind="primary"] {{ color: {ink_on(C.PRI)}; background: {C.PRI};
            border: 1px solid {C.PRI}; font-weight: 600; }}
        QPushButton[kind="primary"]:hover {{ background: {C.PRI_DIM}; }}
        QPushButton[kind="primary"]:focus {{ border: 2px solid {C.WHITE}; }}
        QPushButton[kind="danger"] {{ color: {C.RED}; border: 1px solid {C.RED}; background: transparent; }}
        QPushButton[kind="danger"]:hover, QPushButton[kind="danger"]:focus {{ border: 2px solid {C.RED}; padding: 0 13px; }}
        QPushButton[kind="row"] {{ text-align: left; background: transparent; border: 1px solid transparent;
            padding: 0 10px; margin: 0 -10px; }}
        QPushButton[kind="row"]:hover {{ background: {C.PRI_GHO}; }}
        QPushButton[kind="row"]:focus {{ border: 2px solid {C.PRI}; padding: 0 9px; }}
        QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}
        QScrollBar:vertical {{ background: transparent; width: 10px; }}
        QScrollBar::handle:vertical {{ background: {C.BORDER_B}; border-radius: 5px; min-height: 32px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    """


class Dialog(QDialog):
    """A window of its own beside the main window."""

    def add_page(self, spacing=12) -> QVBoxLayout:
        """The part above the buttons, which scrolls when the screen has less room than it needs."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 16)
        outer.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.page = QWidget()
        self.page.setObjectName("page")
        layout = QVBoxLayout(self.page)
        layout.setContentsMargins(24, 20, 24, 4)
        layout.setSpacing(spacing)
        scroll.setWidget(self.page)
        outer.addWidget(scroll)
        return layout

    def add_footer(self, line):
        line.setContentsMargins(24, 0, 24, 0)
        self.layout().addLayout(line)

    def fit(self, width, height):
        """As large as wanted, or as the screen has room for."""
        available = self.screen().availableGeometry().height() if self.screen() else 768
        self.resize(width, min(height, available - 48))

    def showEvent(self, event):
        super().showEvent(event)
        own_title_bar(self)


def label(text, role="", parent=None) -> QLabel:
    widget = QLabel(text, parent)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(role in ("hint", "error"))
    if role:
        widget.setProperty("role", role)
    return widget


def push(text, callback, kind="") -> QPushButton:
    control = QPushButton(text)
    control.setAccessibleName(text)
    control.setAutoDefault(False)
    if kind:
        control.setProperty("kind", kind)
    control.clicked.connect(lambda _checked=False: callback())
    return control


def set_kind(control, kind):
    """Another look for a button made with `push`."""
    if control.property("kind") != kind:
        control.setProperty("kind", kind)
        control.style().unpolish(control)
        control.style().polish(control)


def card(title="", hint=""):
    """A titled group; returns (frame, layout)."""
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(8)
    if title:
        layout.addWidget(label(title, "section"))
    if hint:
        layout.addWidget(label(hint, "hint"))
    return frame, layout


def field(layout, text, editor, hint=""):
    """Label above its editor, so long labels never squeeze the input."""
    caption = label(text)
    caption.setBuddy(editor)
    if not editor.accessibleName():
        editor.setAccessibleName(text)
    layout.addWidget(caption)
    layout.addWidget(editor)
    if hint:
        layout.addWidget(label(hint, "hint"))
    return editor


def sealed(editor):
    """`editor` with a button that shows what was typed, for keys and passwords."""
    editor.setEchoMode(QLineEdit.EchoMode.Password)
    show = push("Show", lambda: None)
    show.setCheckable(True)
    show.setAccessibleName("Show what you typed")

    def reveal(on):
        editor.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        show.setText("Hide" if on else "Show")
    show.toggled.connect(reveal)
    layout = row(editor, show)
    layout.setStretch(0, 1)
    return layout


def row(*widgets, stretch_first=False):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    if stretch_first:
        layout.addStretch()
    for widget in widgets:
        layout.addWidget(widget)
    return layout


class _Translated(QStyledItemDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.text = i18n.translate(option.text)


class Dropdown(QComboBox):
    """A combo box with a drawn arrow. Scrolling past it never changes the choice.

    Its items stay in English, which is what code saves and compares; the translation is only drawn.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_Translated(self))

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        closed = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = i18n.translate(option.currentText)
        closed.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        closed.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        closed.end()
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor(C.TEXT_DIM), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            x, y = self.width() - 18, self.height() / 2
            painter.drawPolyline([QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)])
        finally:
            painter.end()


class Switch(QCheckBox):
    """A check box drawn as a labelled on/off switch with an optional second line."""

    def __init__(self, text, hint="", parent=None):
        super().__init__(text, parent)
        self.hint = hint
        self._knob = 0.0
        self._animation = None
        self.setAccessibleDescription(hint)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = self.sizePolicy()
        policy.setHeightForWidth(True)
        policy.setHorizontalPolicy(policy.Policy.Expanding)
        policy.setVerticalPolicy(policy.Policy.Minimum)  # a fixed height would cut a hint of several lines
        self.setSizePolicy(policy)
        self.toggled.connect(self._slide)

    def set_hint(self, hint):
        if hint != self.hint:
            self.hint = hint
            self.setAccessibleDescription(hint)
            self.updateGeometry()
            self.update()

    def _slide(self, on):
        motion.stop(self._animation)
        self._animation = None
        start, end = self._knob, float(on)

        def step(value):
            self._knob = start + (end - start) * value
            self.update()

        def done():
            self._animation = None
        if self.isVisible():
            self._animation = motion.animate(self, 140, step, done)
        else:
            step(1.0)

    def hideEvent(self, event):
        motion.stop(self._animation)
        self._animation = None
        self._knob = float(self.isChecked())
        super().hideEvent(event)

    def hitButton(self, _point):
        return True

    def _fonts(self):
        return QFont("Segoe UI", 10), QFont("Segoe UI", 9)

    def _text_heights(self, width):
        from PyQt6.QtGui import QFontMetrics
        title, hint = self._fonts()
        width = max(40, width - 60)
        flags = int(Qt.TextFlag.TextWordWrap)
        tall = QFontMetrics(title).boundingRect(0, 0, width, 1000, flags, self.text()).height()
        low = QFontMetrics(hint).boundingRect(0, 0, width, 1000, flags, i18n.tr(self.hint)).height() if self.hint else 0
        return tall, low

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        tall, low = self._text_heights(width)
        return max(32, tall + low + (14 if low else 12))

    def sizeHint(self):
        return QSize(380, self.heightForWidth(380))

    def minimumSizeHint(self):
        return QSize(220, 32)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setOpacity(1.0 if self.isEnabled() else .5)
            tall, low = self._text_heights(self.width())
            title, hint = self._fonts()
            top = (self.height() - tall - low - (2 if low else 0)) / 2
            width = self.width() - 60
            wrap = Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextDontClip
            painter.setFont(title)
            painter.setPen(QColor(C.TEXT))
            painter.drawText(QRectF(0, top, width, tall + 1), wrap, self.text())
            if self.hint:
                painter.setFont(hint)
                painter.setPen(QColor(C.TEXT_DIM))
                painter.drawText(QRectF(0, top + tall + 2, width, low + 1), wrap, i18n.tr(self.hint))
            track = QRectF(self.width() - 42, self.height() / 2 - 11, 38, 22)
            if self.hasFocus():
                painter.setPen(QPen(QColor(C.PRI), 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(track.adjusted(-3, -3, 3, 3), 14, 14)
            # The outline keeps "off" visible; position, not colour alone, shows the state.
            painter.setPen(QPen(QColor(C.TEXT_DIM), 1.2))
            painter.setBrush(QColor(C.PANEL2))
            painter.drawRoundedRect(track, 11, 11)
            if self._knob > 0:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(qcol(C.PRI, int(255 * self._knob)))
                painter.drawRoundedRect(track, 11, 11)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ink_on(C.PRI)) if self._knob > .5 else QColor(C.TEXT_DIM))
            painter.drawEllipse(QPointF(track.left() + 11 + 16 * self._knob, track.center().y()), 7, 7)
        finally:
            painter.end()


def paint_card(painter, rect, radius=16, edge=None):
    """Rounded floating surface with a soft shadow; `edge` colours its outline. Cheaper than a blur effect."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    dark = 52 if QColor(C.PANEL).lightnessF() < .5 else 30
    for spread in range(8, 0, -1):
        painter.setPen(QPen(QColor(0, 0, 0, round(dark * (1 - spread / 9) ** 2)), 1.5))
        painter.drawRoundedRect(rect.adjusted(-spread, -spread + 1.5, spread, spread + 1.5),
                                radius + spread, radius + spread)
    painter.setPen(QPen(QColor(edge or C.BORDER_B), 1.6 if edge else 1))
    painter.setBrush(QColor(C.PANEL))
    painter.drawRoundedRect(rect, radius, radius)
