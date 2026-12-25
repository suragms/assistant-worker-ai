"""A card over the main window for one thing at a time: settings, a question, a list.

It covers the window it belongs to, so a press beside the card closes it, the keyboard
stays inside, and it moves along when the window changes its size.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QAbstractButton, QApplication, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from theme import own_title_bar, veil
from widgets import motion
from widgets.icons import IconButton
from widgets.motion import between
from widgets.ui_kit import label, paint_card, sheet

_EDGE = 16  # least space between the card and the window


class Sheet(QWidget):
    """Fill `body`, and `footer` for the buttons, then call `open()`. It deletes itself when closed."""

    closed = pyqtSignal()

    def __init__(self, parent, title, hint="", width=440, corner=None, closable=True, edge=None):
        super().__init__(parent)
        self.hide()
        self._wide, self._corner = width, corner  # corner: (right, top) for a menu under a button
        self.closable, self.edge = closable, edge  # edge: a colour for its outline
        self.first, self.primary = None, None  # what has the keyboard first; the button that Enter presses
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # it has the keyboard until Tab moves on
        self._shown, self._animation, self._had_focus = 1.0, None, None
        self.setAccessibleName(title)
        self.setStyleSheet(sheet() + "QScrollArea, QWidget#page { background: transparent; }")
        self._cross = None
        self.card = QWidget(self)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(22, 16, 12, 6)
        self.title = label(title, "title")
        self.title.setWordWrap(True)
        head.addWidget(self.title, stretch=1)
        if closable:
            self._cross = IconButton("close", "Close", self.leave, size=30)
            self._cross.quiet = True
            head.addWidget(self._cross, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.page = QWidget()
        self.page.setObjectName("page")
        self.body = QVBoxLayout(self.page)
        self.body.setContentsMargins(22, 2 if hint else 8, 22, 18)
        self.body.setSpacing(8)
        if hint:
            self.body.addWidget(label(hint, "hint"))
        self._scroll.setWidget(self.page)
        page = QHBoxLayout()
        page.setContentsMargins(0, 0, 4, 0)
        page.addWidget(self._scroll)
        layout.addLayout(page, stretch=1)
        self.footer = QHBoxLayout()
        self.footer.setSpacing(8)
        layout.addLayout(self.footer)
        if parent is not None:
            parent.installEventFilter(self)
        self.page.installEventFilter(self)

    # ── Coming and going ─────────────────────────────────────────────────────

    def open(self):
        self._had_focus = QApplication.focusWidget()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._place()
        (self.first or self).setFocus()

        def step(value):
            self._shown = value
            self._place()
            self.update()
            self._veil_title_bar()
        self._shown = 0.0
        self._animation = motion.animate(self, 170, step, self._arrived)
        return self

    def _arrived(self):
        self._animation = None

    def _veil_title_bar(self):
        """Windows paints the title bar, so the veil over the window does not reach it."""
        around = [child._shown for child in self.parentWidget().children()
                  if isinstance(child, Sheet) and not child.isHidden() and not child._corner]
        own_title_bar(self.window(), max(around, default=0.0))

    def leave(self):
        """What the cross, Esc and a press beside the card do."""
        if self.closable:
            self.dismiss()

    def dismiss(self):
        """Close it. What had the keyboard before gets it back."""
        if self.isHidden():
            return
        motion.stop(self._animation)
        self._animation = None
        self.hide()
        self._veil_title_bar()
        try:
            if self._had_focus is not None and self._had_focus.isVisible():
                self._had_focus.setFocus()
        except RuntimeError:
            pass  # that widget is gone
        self.closed.emit()
        self.deleteLater()

    # ── Layout ───────────────────────────────────────────────────────────────

    def eventFilter(self, watched, event):
        if self.isHidden():  # but not while only the window around it is not shown yet
            pass
        elif watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
            self._place()
        elif watched is self.page and event.type() == QEvent.Type.LayoutRequest:
            self._place()
        return super().eventFilter(watched, event)

    def _place(self):
        self.footer.setContentsMargins(22, 4, 26, 20 if self.footer.count() else 0)  # 4: beside the scroll bar
        wide = max(200, min(self._wide, self.width() - 2 * _EDGE))
        page = self.body.heightForWidth(wide) if self.body.hasHeightForWidth() else self.body.sizeHint().height()
        around = self.card.layout()
        head = around.itemAt(0).layout()
        foot = self.footer.heightForWidth(wide) if self.footer.hasHeightForWidth() else self.footer.sizeHint().height()
        tall = page + foot + (
            head.heightForWidth(wide) if head.hasHeightForWidth() else head.sizeHint().height())
        right, top = self._corner or (0, _EDGE)
        tall = min(tall, self.height() - top - _EDGE)
        if self._corner:
            left = self.width() - right - wide
        else:
            left, top = (self.width() - wide) // 2, max(_EDGE, round((self.height() - tall) * .46))
        self.card.setGeometry(left, round(between(top - 10, top, self._shown)), wide, tall)

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setOpacity(self._shown)
            if not self._corner:
                painter.fillRect(self.rect(), veil())
            paint_card(painter, QRectF(self.card.geometry()), 18, self.edge)
        finally:
            painter.end()

    # ── Mouse and keyboard stay inside ───────────────────────────────────────

    def mousePressEvent(self, event):
        if not self.card.geometry().contains(event.position().toPoint()):
            self.leave()

    def wheelEvent(self, event):
        event.accept()

    def keyPressEvent(self, event):
        if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            super().keyPressEvent(event)
            return
        now = QApplication.focusWidget()
        button = now if isinstance(now, QAbstractButton) else self.primary
        if button is not None and button.isEnabled():
            button.click()

    def _stops(self):
        """What the Tab key visits, in order. The way out comes last."""
        found = [widget for widget in self.card.findChildren(QWidget)
                 if widget.focusPolicy() & Qt.FocusPolicy.TabFocus and widget.isEnabled() and widget.isVisibleTo(self)]
        return sorted(found, key=lambda widget: widget is self._cross)

    def focusNextPrevChild(self, forward):
        stops, now = self._stops(), QApplication.focusWidget()
        if stops:
            place = stops.index(now) + (1 if forward else -1) if now in stops else 0 if forward else -1
            stops[place % len(stops)].setFocus(
                Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason)
        return True


def open_sheets(parent):
    """The sheets that are open over `parent`, the topmost last."""
    return [child for child in parent.children() if isinstance(child, Sheet) and child.isVisible()]
