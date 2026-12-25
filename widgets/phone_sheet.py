"""Connect a phone: a code to scan, and the address and key for typing."""
from __future__ import annotations

import time
from io import BytesIO

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from theme import C, DISPLAY_FONT
from widgets.icons import draw
from widgets.sheet import Sheet
from widgets.ui_kit import label, push

_LASTS = 600  # seconds that a key works


def _code(address):
    """The address as a picture for the phone's camera, or None without the package for it."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(box_size=6, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    code.add_data(address)
    code.make(fit=True)
    data, picture = BytesIO(), QPixmap()
    code.make_image(fill_color="black", back_color="white").save(data, format="PNG")
    picture.loadFromData(data.getvalue())
    return picture


class _Code(QWidget):
    """The code on white paper, which cameras need in any theme, and a tick once it was used."""

    def __init__(self):
        super().__init__()
        self.picture, self.done = None, False
        self.setFixedSize(196, 196)
        self.setAccessibleName("Code to scan with your phone")

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(C.PANEL2 if self.done else "white"))
            area = QRectF(self.rect())
            painter.drawRoundedRect(area, 14, 14)
            if self.done:
                draw(painter, "check", area.adjusted(58, 58, -58, -58), QColor(C.GREEN))
            elif self.picture is not None:
                painter.drawPixmap(area.adjusted(8, 8, -8, -8), self.picture, QRectF(self.picture.rect()))
        finally:
            painter.end()


class PhoneSheet(Sheet):
    """`new_key()` returns (address, key, address with the key in it, address for typing)."""

    def __init__(self, parent, keys, new_key):
        super().__init__(parent, "Control from your phone", width=400)
        self._new_key = new_key
        self.how = label("", "hint")
        self.body.addWidget(self.how)
        self.code = _Code()
        self.body.addSpacing(4)
        self.body.addWidget(self.code, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.body.addSpacing(4)
        self.address = label("", "hint")
        self.address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.address)
        self.key = label("")
        font = QFont(DISPLAY_FONT, 24)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 6)
        self.key.setStyleSheet(f"color: {C.TEXT}; font: 24pt;")
        self.key.setFont(font)
        self.key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.addWidget(self.key)
        self.unsafe = label("The connection is not encrypted: others in your network could read along, and the "
                            "phone's microphone cannot be used. The package “cryptography” on this computer "
                            "changes that.", "hint")
        self.body.addWidget(self.unsafe)
        self.left = label("", "hint")
        self.footer.addWidget(self.left, stretch=1)
        self.again = push("New key", self._renew)
        self.footer.addWidget(self.again)
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        self._show(keys)

    def sizeHint(self):
        return QSize(400, 520)

    def _show(self, keys):
        address, key, whole, typed = (*keys, "", "")[:4]
        self.code.picture = _code(whole or address)
        self.code.setVisible(self.code.picture is not None)
        self.code.update()
        encrypted = address.startswith("https:")
        self.how.setText(
            ("Scan this with your phone's camera." if self.code.picture is not None else
             "Open this address on your phone and enter the key.") + " The phone has to be in the same network."
            + (" It warns you once, because it does not know this computer yet: open the details there and continue."
               if encrypted else ""))
        self.address.setText(("Or open this address and enter the key:\n" if self.code.picture is not None else "")
                             + (typed or address))
        self.key.setText(key)
        self.unsafe.setHidden(encrypted)
        self._until = time.monotonic() + _LASTS
        self._clock.start(1000)
        self._tick()

    def _tick(self):
        left = max(0, round(self._until - time.monotonic()))
        self.left.setText(f"Works for another {left // 60}:{left % 60:02d}" if left else "The key has expired.")
        if not left:
            self._clock.stop()

    def _renew(self):
        keys = self._new_key()
        if keys:
            self._show(keys)

    def show_connected(self):
        self._clock.stop()
        self.code.done = True
        self.code.show()
        self.code.update()
        self.how.setText("Your phone is connected. What you type or say there reaches the assistant.")
        for part in (self.address, self.key, self.unsafe, self.again):
            part.hide()
        self.left.setText("You can close this.")
