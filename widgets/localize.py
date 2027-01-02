"""Puts the window's words into the chosen language, at once and without a restart.

Screens are written in English. A filter on the application notices when a widget appears or its
words change, and translates them; the English is remembered on the widget, so switching back is
exact. Text that is not in the catalog (what the user or the assistant wrote) stays as it is.
Widgets that paint their own words call `core.i18n.tr` while painting.
"""
from __future__ import annotations

import logging

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtGui import QAction, QFont, QFontDatabase
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QDockWidget, QGroupBox, QLabel, QLineEdit,
                             QListWidget, QMenu, QPlainTextEdit, QSystemTrayIcon, QTabWidget, QTextEdit, QWidget)

from core import i18n
from core.paths import resource_path

FONT_FILES = ("assets/fonts/NotoSansMalayalam-Regular.ttf", "assets/fonts/NotoSansMalayalam-Bold.ttf")
MALAYALAM_FONTS = ["Noto Sans Malayalam UI", "Noto Sans Malayalam", "Nirmala UI"]
_ENGLISH = "_i18n_en"     # property: {what: English}
_SHOWN = "_i18n_shown"    # property: {what: what was last put there}
VERBATIM = "i18n_verbatim"  # property: the widget shows the user's or a model's words; leave them
_filter = None


def load_fonts() -> list:
    """The bundled Malayalam font, and it as the fallback behind every Latin family."""
    families: list[str] = []
    for name in FONT_FILES:
        found = QFontDatabase.addApplicationFont(str(resource_path(name)))
        families += QFontDatabase.applicationFontFamilies(found) if found >= 0 else []
    for latin in ("Segoe UI", "Segoe UI Variable Text", "Segoe UI Variable Display"):
        QFont.insertSubstitutions(latin, MALAYALAM_FONTS)
    return families


def _swap(owner, what: str, now: str, put) -> None:
    """Show `now` in the current language, remembering the English it came from."""
    english = owner.property(_ENGLISH) or {}
    shown = owner.property(_SHOWN) or {}
    if what not in english or now != shown.get(what):
        english = {**english, what: now}  # the app put new words there
    wanted = i18n.translate(english[what])
    if wanted != now:
        put(wanted)
    if shown.get(what) != wanted or owner.property(_ENGLISH) != english:
        owner.setProperty(_ENGLISH, english)
        owner.setProperty(_SHOWN, {**shown, what: wanted})


def translate_widget(widget) -> None:
    # Read through QWidget: a screen may have its own attribute called `actions`, `window` and the like.
    if sip.isdeleted(widget) or widget.property(VERBATIM):
        return
    _swap(widget, "tip", QWidget.toolTip(widget), widget.setToolTip)
    _swap(widget, "name", QWidget.accessibleName(widget), widget.setAccessibleName)
    _swap(widget, "about", QWidget.accessibleDescription(widget), widget.setAccessibleDescription)
    if QWidget.isWindow(widget):
        _swap(widget, "title", QWidget.windowTitle(widget), widget.setWindowTitle)
    if isinstance(widget, (QLabel, QAbstractButton)):
        _swap(widget, "text", widget.text(), widget.setText)
    elif isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
        _swap(widget, "hint", widget.placeholderText(), widget.setPlaceholderText)
        if isinstance(widget, QPlainTextEdit) and widget.isReadOnly():
            _swap(widget, "body", widget.toPlainText(), widget.setPlainText)
    elif isinstance(widget, QGroupBox):
        _swap(widget, "text", widget.title(), widget.setTitle)
    elif isinstance(widget, QListWidget):
        for row in range(widget.count()):
            item = widget.item(row)
            english = item.data(Qt.ItemDataRole.UserRole + 7)
            if english is None or item.text() != item.data(Qt.ItemDataRole.UserRole + 8):
                english = item.text()
            wanted = i18n.translate(english)
            if wanted != item.text():
                item.setText(wanted)
            item.setData(Qt.ItemDataRole.UserRole + 7, english)
            item.setData(Qt.ItemDataRole.UserRole + 8, wanted)
    elif isinstance(widget, QTabWidget):
        for row in range(widget.count()):
            _swap(widget, f"tab{row}", widget.tabText(row), lambda text, row=row: widget.setTabText(row, text))
    elif isinstance(widget, QDockWidget):
        _swap(widget, "title", widget.windowTitle(), widget.setWindowTitle)
    for action in QWidget.actions(widget):
        translate_action(action)


def source(widget) -> str:
    """The English behind the words a widget shows, for copying them to another one."""
    now = widget.text()
    english, shown = widget.property(_ENGLISH) or {}, widget.property(_SHOWN) or {}
    return english["text"] if "text" in english and shown.get("text") == now else now


def translate_action(action: QAction) -> None:
    _swap(action, "text", action.text(), action.setText)


def translate_tree(root: QWidget) -> None:
    translate_widget(root)
    for child in QWidget.findChildren(root, QWidget):
        translate_widget(child)
    menus = QWidget.findChildren(root, QMenu) + ([root] if isinstance(root, QMenu) else [])  # the tray's menu has no parent
    for menu in menus:
        for action in menu.actions():
            translate_action(action)


class _Filter(QObject):
    """Collects the windows that changed and translates them once, after the event is done."""

    def __init__(self, app):
        super().__init__(app)
        self.dirty: dict = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(0)
        self.timer.timeout.connect(self.run)
        self.running = False

    def eventFilter(self, watched, event):
        if (not self.running and i18n.language() != "en" and isinstance(watched, QWidget) and event.type() in (
                QEvent.Type.Show, QEvent.Type.LayoutRequest, QEvent.Type.ToolTipChange,
                QEvent.Type.WindowTitleChange, QEvent.Type.UpdateLater, QEvent.Type.Polish)):
            self.mark(QWidget.window(watched))
        return False

    def mark(self, window) -> None:
        self.dirty[id(window)] = window
        if not self.timer.isActive():
            self.timer.start()

    def run(self) -> None:
        self.running = True  # our own changes must not schedule another pass
        try:
            while self.dirty:
                window = self.dirty.popitem()[1]
                if not sip.isdeleted(window):
                    try:
                        translate_tree(window)
                    except Exception:  # an error raised from a Qt callback would end the app
                        logging.getLogger(__name__).exception("A window could not be translated")
        finally:
            self.running = False


def retranslate_all(_code: str = "") -> None:
    app = QApplication.instance()
    if app is None:
        return
    if _filter:
        _filter.running = True
    try:
        for window in app.topLevelWidgets():
            translate_tree(window)
            window.update()
            for tray in window.findChildren(QSystemTrayIcon):
                _swap(tray, "tip", tray.toolTip(), tray.setToolTip)
    finally:
        if _filter:
            _filter.running = False


def refresh_soon(widget: QWidget) -> None:
    """For a list refilled in place, which sends no event a filter can see."""
    if _filter and i18n.language() != "en":
        _filter.mark(QWidget.window(widget))


def install(app: QApplication) -> None:
    """Once per application."""
    global _filter
    if _filter is not None and not sip.isdeleted(_filter) and _filter.parent() is app:
        return
    load_fonts()
    _filter = _Filter(app)
    app.installEventFilter(_filter)
    i18n.unsubscribe(retranslate_all)
    i18n.subscribe(retranslate_all)
    i18n.load()
    retranslate_all()
