"""A small type-anywhere command line, opened with Ctrl+F9.

What you type is always the first row, so Enter runs exactly that. Suggestions run
only after you move to one with the arrow keys or click it.
"""
from __future__ import annotations

from collections import deque
import os
import threading

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                             QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from core import routines
from core.hotkey import PushToTalk
from core import i18n
from theme import C
from widgets import motion
from widgets.ui_kit import paint_card
from widgets.voice_orb import VoiceOrbWidget

CHORD = ("ctrl", "f9")
COMMANDS = (("Snap left", "Window"), ("Snap right", "Window"), ("Maximize window", "Window"),
            ("Minimize window", "Window"), ("Restore window", "Window"),
            ("Open downloads", "Folder"), ("Open documents", "Folder"), ("List routines", "Routine"))
MARGIN, WIDTH, ROW, HEADING, MOST_ROWS = 12, 600, 38, 26, 7
_COMMAND, _TAG = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


class _Rows(QStyledItemDelegate):
    def sizeHint(self, _option, index):
        return QSize(100, ROW if index.data(_COMMAND) else HEADING)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(option.rect).adjusted(0, 1, 0, -1)
        text = index.data(Qt.ItemDataRole.DisplayRole)
        middle = Qt.AlignmentFlag.AlignVCenter
        if not index.data(_COMMAND):
            painter.setFont(QFont("Segoe UI", 9))
            painter.setPen(QColor(C.TEXT_DIM))
            painter.drawText(area.adjusted(12, 4, -12, 0), middle, i18n.tr(text))
            painter.restore()
            return
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        if chosen or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(C.PRI_GHO if chosen else C.PANEL2))
            painter.drawRoundedRect(area, 8, 8)
        painter.setFont(QFont("Segoe UI", 9))
        tag = "Enter ↵" if chosen else i18n.tr(index.data(_TAG))
        space = QFontMetrics(painter.font()).horizontalAdvance(tag) + 12
        painter.setPen(QColor(C.TEXT_DIM))
        painter.drawText(area.adjusted(12, 0, -12, 0), middle | Qt.AlignmentFlag.AlignRight, tag)
        painter.setFont(QFont("Segoe UI", 11))
        painter.setPen(QColor(C.TEXT))
        room = area.adjusted(12, 0, -12 - space, 0)
        painter.drawText(room, middle, QFontMetrics(painter.font()).elidedText(
            i18n.tr(text), Qt.TextElideMode.ElideRight, int(room.width())))
        painter.restore()


class CommandBar(QWidget):
    pressed = pyqtSignal()

    def __init__(self, window):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Command bar")
        self.window_ = window
        self._previous = None
        self._opening = None
        self._recent = deque(maxlen=3)  # this session only, never written to disk
        self._routines = []

        self.orb = VoiceOrbWidget()
        self.orb.setFixedSize(34, 34)
        self.orb.set_reduce_motion(True)  # a still emblem here; the bar is open only briefly
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask or type a command")
        self.input.setAccessibleName("Command bar")
        self.input.setMaxLength(2000)
        self.input.installEventFilter(self)
        self.input.textChanged.connect(self._fill)
        self.list = QListWidget()
        self.list.setAccessibleName("Suggestions")
        self.list.setItemDelegate(_Rows(self.list))
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self._clicked)

        top = QHBoxLayout()
        top.setContentsMargins(14, 0, 16, 0)
        top.setSpacing(8)
        top.addWidget(self.orb)
        top.addWidget(self.input)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN + 34)
        layout.setSpacing(0)
        layout.addLayout(top)
        layout.addWidget(self.list)
        self.input.setFixedHeight(56)
        self.setFixedWidth(WIDTH + 2 * MARGIN)

        self.input.returnPressed.connect(self.submit)
        QShortcut(QKeySequence("Esc"), self).activated.connect(self.dismiss)
        self.pressed.connect(self.toggle)
        # The key is watched on its own thread; the signal hops to the Qt thread.
        self.hotkey = PushToTalk(lambda held: held and self.pressed.emit(), CHORD)
        if self.hotkey.start() != "global":
            QShortcut(QKeySequence("Ctrl+F9"), window).activated.connect(self.toggle)

    # ── Rows ─────────────────────────────────────────────────────────────────

    def _groups(self, text):
        """(heading, [(label, command, tag)]) for what is typed so far."""
        needle = text.lower()
        saved = [(f"Run routine {name}", f"run routine {name}", "Routine") for name in self._routines]
        commands = [(label, label.lower(), tag) for label, tag in COMMANDS]
        if not needle:
            return [("Recent", [(value, value, "") for value in self._recent]),
                    ("Routines", saved[:3]), ("Commands", commands)]
        return [("", [(text, text, "")]),
                ("Suggestions", [entry for entry in saved + commands
                                 if needle in entry[0].lower() and needle != entry[1]])]

    def _fill(self, _text=""):
        text = self.input.text().strip()
        self.list.clear()
        height = count = 0
        for heading, entries in self._groups(text):
            entries = entries[:max(0, MOST_ROWS - count)]
            if not entries:
                continue
            if heading:
                item = QListWidgetItem(heading)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(item)
                height += HEADING
            for label, command, tag in entries:
                item = QListWidgetItem(label)
                item.setData(_COMMAND, command)
                item.setData(_TAG, tag)
                self.list.addItem(item)
                height += ROW
                count += 1
        if text:
            self.list.setCurrentRow(0)
        self.list.setFixedHeight(height + 12)
        self.setFixedHeight(MARGIN * 2 + 34 + 56 + height + 12)

    def _move(self, step):
        rows = [row for row in range(self.list.count()) if self.list.item(row).data(_COMMAND)]
        if not rows:
            return
        current = self.list.currentRow()
        if current in rows:
            self.list.setCurrentRow(rows[(rows.index(current) + step) % len(rows)])
        else:
            self.list.setCurrentRow(rows[0 if step > 0 else -1])
        # Focus stays in the input, so say the choice there for screen readers.
        self.input.setAccessibleDescription("Selected: " + self.list.currentItem().text())

    def _clicked(self, item):
        if item.data(_COMMAND):
            self._run(item.data(_COMMAND))

    def eventFilter(self, watched, event):
        if watched is self.input and event.type() == QEvent.Type.KeyPress \
                and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self._move(1 if event.key() == Qt.Key.Key_Down else -1)
            return True
        return super().eventFilter(watched, event)

    # ── Open, close, run ─────────────────────────────────────────────────────

    def toggle(self):
        if self.isVisible():
            self.dismiss()
            return
        if os.name == "nt":
            import ctypes
            self._previous = ctypes.windll.user32.GetForegroundWindow()
        self._routines = sorted(routines.load())
        self._style()
        self.input.clear()
        self.input.setAccessibleDescription("")
        self._fill()
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        x = area.center().x() - self.width() // 2
        y = area.top() + min(area.height() // 5, max(0, area.height() - self.height()))

        def step(value):
            self.setWindowOpacity(value)
            self.move(x, y - round(10 * (1 - value)))

        step(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        self._opening = motion.animate(self, 150, step)

    def _style(self):
        self.input.setStyleSheet(f"QLineEdit {{ color: {C.TEXT}; background: transparent; border: none; "
                                 f"font: 14pt 'Segoe UI'; selection-background-color: {C.PRI_DIM}; }}")
        self.list.setStyleSheet("QListWidget { background: transparent; border: none; outline: 0; "
                                "padding: 6px 8px; }")

    def hideEvent(self, event):
        motion.stop(self._opening)
        self._opening = None
        super().hideEvent(event)

    def dismiss(self):
        self.hide()  # at once: the previous window must get the keyboard back
        if self._previous:
            import ctypes
            ctypes.windll.user32.SetForegroundWindow(self._previous)
            self._previous = None

    def submit(self):
        item = self.list.currentItem()
        self._run(item.data(_COMMAND) if item and item.data(_COMMAND) else self.input.text().strip())

    def _run(self, text):
        if not text:
            return  # nothing typed or chosen yet, so stay open
        self.dismiss()
        callback = getattr(self.window_, "on_text_command", None)
        if callback:
            if text in self._recent:
                self._recent.remove(text)
            self._recent.appendleft(text)
            self.window_._log.append_log(f"You: {text}")
            threading.Thread(target=callback, args=(text,), daemon=True).start()

    def shutdown(self):
        self.hotkey.stop()
        self.hide()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            area = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
            paint_card(painter, area, 14)
            painter.setPen(QPen(QColor(C.BORDER), 1))
            foot = area.bottom() - 34
            for y in (area.top() + 56, foot):
                painter.drawLine(int(area.left()) + 1, int(y), int(area.right()) - 1, int(y))
            painter.setFont(QFont("Segoe UI", 9))
            measure = QFontMetrics(painter.font())
            x = area.left() + 16
            for key, meaning in (("↑↓", "Choose"), ("Enter", "Run"), ("Esc", "Close")):
                width = measure.horizontalAdvance(key) + 12
                cap = QRectF(x, foot + 7, width, 20)
                painter.setPen(QPen(QColor(C.BORDER_B), 1))
                painter.setBrush(QColor(C.PANEL2))
                painter.drawRoundedRect(cap, 5, 5)
                painter.setPen(QColor(C.TEXT_MED))
                painter.drawText(cap, Qt.AlignmentFlag.AlignCenter, key)
                x += width + 7
                painter.setPen(QColor(C.TEXT_DIM))
                painter.drawText(QRectF(x, foot, 90, 34), Qt.AlignmentFlag.AlignVCenter, i18n.tr(meaning))
                x += measure.horizontalAdvance(i18n.tr(meaning)) + 18
        finally:
            painter.end()
