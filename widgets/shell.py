"""The application shell: a sidebar that folds to icons, the bar along the top, and notifications."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QEvent, QPoint, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPixmap
from PyQt6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from core import i18n, notifications, version
from core.paths import get_icon_path
from theme import C, DISPLAY_FONT, DURATION, RADIUS, SIZE, TEXT_FONT, qcol
from widgets import icons, motion
from widgets.icons import IconButton
from widgets.ui_kit import label, sheet

# key, icon, English title. Each key is one place in the window.
NAV = (
    ("home", "home", "Home Dashboard"), ("assistant", "chat", "AI Assistant"), ("voice", "voice", "Voice Assistant"),
    ("agents", "agents", "Agent Command Center"), ("tasks", "tasks", "Task Manager"),
    ("project", "project", "Project Intelligence"), ("coding", "code", "Coding Workspace"),
    ("research", "search", "Research Center"), ("knowledge", "book", "Knowledge Base"),
    ("memory", "bookmark", "Memory Center"), ("automation", "automation", "Automation Center"),
    ("integrations", "plug", "Integrations"), ("system", "pulse", "System Monitoring"),
    ("settings", "sliders", "Settings"),
)
# The workspace pages each place shows, as tabs when there is more than one.
GROUPS = {
    "agents": ("Team",), "tasks": ("Activity", "Today", "Overview"), "project": ("Intelligence", "Decisions"),
    "coding": ("Code",), "research": ("Research",), "knowledge": ("Documents",), "memory": ("Memory",),
    "automation": ("Workflows",), "integrations": ("Services",), "system": ("System", "Health", "Screen"),
    "settings": ("Settings", "Privacy", "Permissions", "About"),
}


def title_of(key: str) -> str:
    return next(title for found, _, title in NAV if found == key)


class NavItem(QAbstractButton):
    """A place in the sidebar. Folded, only its icon shows and the title is its tooltip."""

    def __init__(self, key: str, icon: str, title: str):
        super().__init__()
        self.key, self.icon_name, self.english = key, icon, title
        self.folded = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setText(title)
        self.setToolTip(title)
        self.setAccessibleName(title)

    def sizeHint(self):
        return QSize(SIZE["sidebar"] - 20, 40)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            chosen, over = self.isChecked(), self.underMouse()
            area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            painter.setPen(Qt.PenStyle.NoPen)
            if chosen or over:
                painter.setBrush(qcol(C.PRI_GHO, 255 if chosen else 150))
                painter.drawRoundedRect(area, RADIUS["control"], RADIUS["control"])
            if chosen:
                painter.setBrush(QColor(C.PRI))
                painter.drawRoundedRect(QRectF(1, 11, 3, self.height() - 22), 1.5, 1.5)
            if self.hasFocus():
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QColor(C.PRI))
                painter.drawRoundedRect(area, RADIUS["control"], RADIUS["control"])
            ink = C.WHITE if chosen else C.TEXT if over else C.TEXT_DIM
            size = SIZE["icon"]
            left = (self.width() - size) / 2 if self.folded else 13
            icons.draw(painter, self.icon_name, QRectF(left, (self.height() - size) / 2, size, size),
                       QColor(C.PRI if chosen else ink))
            if not self.folded:
                painter.setPen(QColor(ink))
                painter.setFont(QFont(TEXT_FONT, 10, QFont.Weight.DemiBold if chosen else QFont.Weight.Normal))
                room = QRectF(44, 0, self.width() - 50, self.height())
                words = painter.fontMetrics().elidedText(i18n.tr(self.english), Qt.TextElideMode.ElideRight,
                                                         int(room.width()))
                painter.drawText(room, Qt.AlignmentFlag.AlignVCenter, words)
        finally:
            painter.end()


class AppSidebar(QWidget):
    chosen = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#sidebar {{ background: {C.BG}; border-right: 1px solid {C.BORDER}; }}")
        self.folded = False
        self._animation = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(2)
        self.fold = IconButton("menu", "Collapse the sidebar", self.toggle, size=36)
        self.fold.quiet = True
        layout.addWidget(self.fold, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addSpacing(8)
        self.items = {}
        group = QButtonGroup(self)
        for key, icon, title in NAV:
            item = NavItem(key, icon, title)
            group.addButton(item)
            item.clicked.connect(lambda _checked=False, key=key: self.chosen.emit(key))
            if key == "settings":
                layout.addStretch()
            layout.addWidget(item)
            self.items[key] = item
        self.setFixedWidth(SIZE["sidebar"])

    def select(self, key: str) -> None:
        self.items[key].setChecked(True)
        for item in self.items.values():
            item.update()

    def toggle(self) -> None:
        self.set_folded(not self.folded)

    def set_folded(self, folded: bool, animate: bool = True) -> None:
        if folded == self.folded:
            return
        self.folded = folded
        for item in self.items.values():
            item.folded = folded
            item.update()
        target = SIZE["rail"] if folded else SIZE["sidebar"]
        if self._animation:
            self._animation.stop()
        if not animate or not self.isVisible() or motion.reduced():
            self.setFixedWidth(target)
            return
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(DURATION["normal"])
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.setStartValue(self.width())
        self._animation.setEndValue(target)
        self._animation.valueChanged.connect(lambda width: self.setFixedWidth(int(width)))
        self._animation.start()


class LanguageSelector(QWidget):
    """English | മലയാളം. The change applies at once."""

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Application language")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.buttons = {}
        group = QButtonGroup(self)
        for number, (code, name) in enumerate(i18n.LANGUAGES.items()):
            button = QPushButton(name)
            button.setCheckable(True)
            button.setAccessibleName(name)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty("i18n_verbatim", True)  # each language is named in itself
            side = "left" if number == 0 else "right"
            button.setStyleSheet(f"""
                QPushButton {{ color: {C.TEXT_DIM}; background: {C.PANEL2}; border: 1px solid {C.BORDER_B};
                    border-top-{side}-radius: 10px; border-bottom-{side}-radius: 10px; padding: 0 12px;
                    min-height: 30px; font: 10pt "Segoe UI"; }}
                QPushButton:checked {{ color: {C.WHITE}; background: {C.PRI_GHO}; border-color: {C.PRI}; }}
                QPushButton:focus {{ border: 2px solid {C.PRI}; }}""")
            button.clicked.connect(lambda _checked=False, code=code: i18n.set_language(code))
            group.addButton(button)
            layout.addWidget(button)
            self.buttons[code] = button
        i18n.subscribe(self.show_language)
        self.show_language(i18n.language())

    def show_language(self, code: str) -> None:
        self.buttons[code].setChecked(True)


class NotificationPanel(QFrame):
    """What was reported lately, newest first. It only shows; it does nothing by itself."""

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("card")
        self.setStyleSheet(sheet() + f"""
            QListWidget {{ background: {C.PANEL}; color: {C.TEXT}; border: none; font: 10pt "Segoe UI"; }}
            QListWidget::item {{ padding: 8px; border-bottom: 1px solid {C.BORDER}; }}""")
        layout = QVBoxLayout(self)
        layout.addWidget(label("Notifications", "section"))
        self.listing = QListWidget()
        self.listing.setAccessibleName("Notifications")
        self.listing.setWordWrap(True)
        layout.addWidget(self.listing)
        self.setFixedSize(360, 380)

    def open_under(self, anchor) -> None:
        self.listing.clear()
        for sent in reversed(notifications.history()[-30:]):
            self.listing.addItem(f"{sent['at'][5:16].replace('T', ' ')}  {sent['title']}\n{sent['text']}")
        if not self.listing.count():
            self.listing.addItem("There are no notifications.")
        self.move(anchor.mapToGlobal(QPoint(anchor.width() - self.width(), anchor.height() + 6)))
        self.show()


class TopNavigation(QWidget):
    """Logo, where you are, search, language, theme, notifications, status and settings."""

    searched = pyqtSignal(str)
    theme_asked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("topbar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget#topbar {{ background: {C.BG}; border-bottom: 1px solid {C.BORDER}; }}")
        self.setFixedHeight(SIZE["topbar"])
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(16, 0, 14, 0)
        self.row.setSpacing(8)
        self.logo = QLabel()
        picture = QPixmap(str(get_icon_path()))
        if not picture.isNull():
            self.logo.setPixmap(picture.scaled(28, 28, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
        self.logo.setAccessibleName(version.PRODUCT)
        self.row.addWidget(self.logo)
        self.page = QLabel()
        self.page.setFont(QFont(DISPLAY_FONT, 13, QFont.Weight.DemiBold))
        self.page.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search everything")
        self.search.setAccessibleName("Search everything")
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(f"""
            QLineEdit {{ color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 10px;
                padding: 0 12px; min-height: 34px; font: 10pt "Segoe UI"; }}
            QLineEdit:focus {{ border: 2px solid {C.PRI}; padding: 0 11px; }}""")
        self.search.setMinimumWidth(90)
        self.search.setMaximumWidth(340)
        self.search.returnPressed.connect(lambda: self.searched.emit(self.search.text().strip()))
        self.languages = LanguageSelector()
        self.theme = IconButton("sun", "Switch between light and dark", self.theme_asked.emit)
        self.bell = IconButton("bell", "Notifications", self._show_notifications)
        for button in (self.theme, self.bell):
            button.quiet = True
        self.notifications = None

    def arrange(self, who, provider, connection, extras) -> None:
        """`who` is the assistant's name, the rest belongs to the window and is kept by it."""
        for widget in (who, self.page):
            self.row.addWidget(widget)
        self.row.addWidget(provider)
        self.row.addWidget(connection)
        self.row.addStretch()
        self.row.addWidget(self.search, 1)
        for widget in (self.languages, *extras, self.theme, self.bell):
            self.row.addWidget(widget)

    def _show_notifications(self) -> None:
        if self.notifications is None:
            self.notifications = NotificationPanel(self)
        self.notifications.open_under(self.bell)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # In a narrow window the less needed parts give way, so nothing is cut off.
        self.logo.setVisible(self.width() > 760)
        self.page.setVisible(self.width() > 980)
        self.search.setVisible(self.width() > 860)
